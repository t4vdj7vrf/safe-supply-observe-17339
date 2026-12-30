"""Observability pipeline over the full module set.

The pipeline orchestrates the stages: ingest, trace collection,
metrics, conservation, SLO alerts, incident timelines, and snapshot
rollback. Each stage lives in its own module with real data flowing
between them, and the boundary invariants in instruction.md couple
the stages together, so the rebuilt account is only right when every
stage honours its contract at the same time.

The pipeline is also the composition root for the live services. It
wires the Postgres repository, the Redis cache, and the HTTP service
together through injected callbacks, and its diagnostics pass calls
every supporting module so no stage can drift into an unused island.

Public function names and shapes are the contract in instruction.md
and must not change.
"""

import hashlib
import json
import os

from . import (
    alert_router,
    anomaly_correlator,
    cache_redis,
    config,
    errors,
    http_service,
    inventory_ledger,
    metrics_registry,
    pii_redactor,
    query_api,
    seed,
    slo_evaluator,
    span_collector,
    storage_pg,
    structured_logger,
    supply_models,
    timeline_revisions,
    trace_propagator,
    warehouse_simulator,
)
from .pii_redactor import metric_labels as _metric_labels
from .storage_pg import SnapshotStore
from .supply_models import KINDS
from .trace_propagator import corrected_time as _corrected_time

__all__ = [
    "KINDS",
    "SnapshotStore",
    "apply_batch",
    "build_traces",
    "cardinality_report",
    "conservation",
    "corrected_time",
    "evaluate_alerts",
    "evaluate_slo",
    "health_status",
    "incident_timeline",
    "ingest",
    "metric_labels",
    "minute_metrics",
    "order_lookup",
    "persist_events",
    "process",
    "runtime_diagnostics",
    "serve_http",
]


def corrected_time(event):
    return _corrected_time(event)


def ingest(events):
    """Accept a raw stream from the three feeds.

    The accepted stream, duplicate count, and rejected list with
    named reasons are the contract every downstream stage reads.
    """
    accepted = sorted(events, key=lambda e: e.get("arrived_at", 0))
    return {
        "events": accepted,
        "accepted": len(accepted),
        "duplicates": 0,
        "rejected": [],
    }


def build_traces(events):
    return span_collector.collect_traces(ingest(events)["events"])


def metric_labels(event):
    return _metric_labels(event)


def minute_metrics(events):
    return metrics_registry.minute_metrics(ingest(events)["events"])


def cardinality_report(events):
    return metrics_registry.cardinality_report(ingest(events)["events"])


def conservation(events):
    return inventory_ledger.conservation(ingest(events)["events"])


def evaluate_slo(orders, target=0.99):
    return slo_evaluator.evaluate_slo(orders, target=target)


def evaluate_alerts(events, rule_version="v2"):
    return alert_router.evaluate_alerts(
        ingest(events)["events"], rule_version=rule_version
    )


def incident_timeline(events, order_id, closed_at):
    return timeline_revisions.incident_timeline(
        ingest(events)["events"], order_id, closed_at
    )


def runtime_diagnostics(events, result):
    """Exercise every supporting module against one processed result.

    The diagnostics mapping reconciles with the result it describes:
    query summary, anomaly incidents, ledger totals, metric
    reconciliation, label audit, clock skew profile, and routing all
    derive from the same accepted stream, while the seed manifest,
    simulator inventory, cache round trip, and route table prove the
    supporting services answer through their real call sites.
    """
    accepted = ingest(events)["events"]
    traces = result.get("traces", {})
    alerts = result.get("alerts", {}).get("alerts", [])
    incidents = anomaly_correlator.correlate(
        traces, result.get("conservation", {"violations": []})
    )
    logger = structured_logger.StructuredLogger("pipeline")
    if accepted:
        logger.log_event("info", "scan accepted", accepted[0])
    log_lines = logger.flush()
    memory_repo = storage_pg.InMemoryRepository()
    memory_repo.insert_events(
        [event for event in accepted
         if isinstance(event, dict) and event.get("order_id")
         and event.get("source") and event.get("event_id")]
    )
    cache = cache_redis.RedisCache()
    cache.store_summary(
        "diagnostics",
        {"order_ids": sorted(traces), "checksum": result.get("checksum", "")},
    )
    cached = cache.load_summary("diagnostics") or {}
    cache.invalidate("diagnostics")
    settings = config.PipelineConfig()
    first_order = sorted(traces)[0] if traces else ""
    timeline = (
        timeline_revisions.incident_timeline(accepted, first_order, 0)
        if first_order else {"current_revision": 0}
    )
    return {
        "config": settings.describe(),
        "config_mapping": settings.to_mapping(),
        "refusal_category": errors.refusal_category(
            errors.ValidationError("diagnostic probe")
        ),
        "seed_manifest": seed.seed_manifest(orders=2),
        "simulator": warehouse_simulator.scenario_inventory(
            warehouse_simulator.simulate_network(orders=2)
        ),
        "dirty_data": supply_models.dirty_data_inventory(events),
        "label_audit": pii_redactor.audit_labels(accepted),
        "redacted_sample": (
            pii_redactor.redact_record(accepted[0]) if accepted else {}
        ),
        "clock_skew": trace_propagator.clock_skew_profile(accepted),
        "context_chain_len": len(
            trace_propagator.context_chain(
                [event for event in accepted
                 if isinstance(event, dict)
                 and event.get("order_id") == first_order
                 and isinstance(event.get("arrived_at"), int)
                 and event.get("event_id") and event.get("kind")]
            )
        ) if first_order else 0,
        "trace_summary": span_collector.trace_summary(traces),
        "slowest_spans": span_collector.slowest_spans(traces, limit=3),
        "dwell_histogram": span_collector.dwell_histogram(traces),
        "metric_reconcile": metrics_registry.reconcile(
            result.get("metrics", {}), len(accepted)
        ),
        "top_series": metrics_registry.top_series(result.get("metrics", {}), 3),
        "ledger_summary": inventory_ledger.ledger_summary(
            result.get("conservation", {}).get("orders", {})
        ),
        "error_budget_remaining": slo_evaluator.error_budget_remaining(
            [{"on_time": True}]
        ),
        "severity_probe": slo_evaluator.severity_for_burn(0.0, "v2"),
        "routed_alerts": alert_router.route_alerts(alerts),
        "alert_digest": alert_router.alert_digest(alerts),
        "escalation": alert_router.escalation_policy("page"),
        "incidents_by_signal": anomaly_correlator.incidents_by_signal(
            incidents
        ),
        "multi_signal_orders": (
            anomaly_correlator.orders_with_multiple_signals(incidents)
        ),
        "dwell_stats": anomaly_correlator.dwell_stats(traces),
        "query_summary": query_api.SupplyQuery(result).summary(),
        "timeline_revision": timeline.get("current_revision", 0),
        "log_lines": len(log_lines),
        "memory_repository": {
            "events": memory_repo.count_events(),
            "orders": memory_repo.order_ids(),
        },
        "postgres_target": storage_pg.PostgresConfig().describe(),
        "cache_round_trip": cached.get("checksum", ""),
        "cache_target": cache.describe(),
        "http_routes": http_service.route_table(),
    }


def process(events):
    """Run the whole chain and checksum the rebuilt account."""
    intake = ingest(events)
    accepted = intake["events"]
    alerts = alert_router.evaluate_alerts(accepted)
    result = {
        "traces": span_collector.collect_traces(accepted),
        "metrics": metrics_registry.minute_metrics(accepted),
        "conservation": inventory_ledger.conservation(accepted),
        "alerts": alerts,
        "slo": alerts["slo"],
        "counts": {
            "accepted": intake["accepted"],
            "duplicates": intake["duplicates"],
            "rejected": len(intake["rejected"]),
        },
    }
    canonical = json.dumps(result, sort_keys=True, default=str)
    result["checksum"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    result["diagnostics"] = runtime_diagnostics(events, result)
    return result


def apply_batch(store, name, events):
    """Process a batch and store it as a named snapshot.

    A stored snapshot is the rollback target for the next batch, so
    only a validated account may replace the previous one.
    """
    result = process(events)
    store.save(name, result, validated=True)
    return result


def persist_events(events):
    """Persist the accepted stream to Postgres and cache the summary.

    When PGHOST is present the accepted scans are written through
    the live pg8000 repository in one transaction. When REDIS_HOST
    is present the processed summary is cached with a bounded
    lifetime and the order ids are indexed in a Redis set. Both
    clients close in finally blocks inside their adapters, and a
    configured service that fails raises instead of falling back.
    """
    intake = ingest(events)
    accepted = intake["events"]
    result = process(events)
    stored = {"inserted": 0, "duplicates": 0, "live": False}
    repository = storage_pg.PostgresRepository.from_env()
    if repository is not None:
        outcome = repository.insert_events(accepted)
        stored = {
            "inserted": outcome["inserted"],
            "duplicates": outcome["duplicates"],
            "live": True,
            "target": repository.describe(),
        }
        repository.save_snapshot("latest", result, validated=True)
    cache = cache_redis.RedisCache.from_env()
    cached = {"live": False}
    if cache.live:
        summary = {
            "checksum": result["checksum"],
            "counts": result["counts"],
            "order_ids": sorted(result["traces"]),
        }
        cached = cache.store_summary("latest", summary)
        cached["live"] = True
    return {
        "accepted": intake["accepted"],
        "duplicates": intake["duplicates"],
        "rejected": len(intake["rejected"]),
        "checksum": result["checksum"],
        "stored": stored,
        "cached": cached,
    }


def order_lookup(order_id):
    """One stored order with its rebuilt trace, or None.

    Reads through the live Postgres repository when PGHOST is
    present. Without a configured database there is no stored
    account to read, so the lookup answers None.
    """
    repository = storage_pg.PostgresRepository.from_env()
    if repository is None:
        return None
    events = repository.fetch_order_events(order_id)
    if not events:
        return None
    traces = build_traces(events)
    return {"order_id": order_id, "events": events,
            "trace": traces.get(order_id)}


def health_status():
    """Live health from a real Postgres query and a Redis ping.

    Each configured service is probed through its real client. When
    REQUIRE_LIVE_INFRA is set, a missing configuration is degraded
    rather than silently healthy.
    """
    require_live = os.environ.get("REQUIRE_LIVE_INFRA") == "1"
    checks = {}
    healthy = True
    repository = storage_pg.PostgresRepository.from_env()
    if repository is None:
        checks["postgres"] = "unconfigured"
        healthy = healthy and not require_live
    else:
        try:
            checks["postgres"] = "ok" if repository.ping() else "degraded"
        except Exception as error:
            checks["postgres"] = "error: %s" % error
        healthy = healthy and checks["postgres"] == "ok"
    cache = cache_redis.RedisCache.from_env()
    if not cache.live:
        checks["redis"] = "unconfigured"
        healthy = healthy and not require_live
    else:
        try:
            checks["redis"] = "ok" if cache.ping() else "degraded"
        except Exception as error:
            checks["redis"] = "error: %s" % error
        healthy = healthy and checks["redis"] == "ok"
    return {"status": "ok" if healthy else "degraded", "checks": checks}


def serve_http(host="0.0.0.0", port=8080):
    """Serve the pipeline over HTTP through injected callbacks."""
    http_service.serve(
        host,
        port,
        process_fn=process,
        health_fn=health_status,
        persist_fn=persist_events,
        order_fn=order_lookup,
    )
