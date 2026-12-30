"""Supply chain observability pipeline package.

The public contract is the pipeline surface below. Supporting modules
carry the stage implementations: supply_models for the event contract,
trace_propagator for clock and context, span_collector for traces,
structured_logger and pii_redactor for log and label hygiene,
metrics_registry for minute buckets, inventory_ledger for quantity
conservation, slo_evaluator and alert_router for versioned burn
alerts, anomaly_correlator for incident signals, timeline_revisions
for backfill revisions, warehouse_simulator for deterministic fault
scenarios, query_api for read side questions, storage_pg for the live
Postgres adapter and snapshot store, cache_redis for the Redis
summary cache, and http_service for the TCP HTTP transport.
"""

from .pipeline import (
    KINDS,
    SnapshotStore,
    apply_batch,
    build_traces,
    cardinality_report,
    conservation,
    corrected_time,
    evaluate_alerts,
    evaluate_slo,
    health_status,
    incident_timeline,
    ingest,
    metric_labels,
    minute_metrics,
    order_lookup,
    persist_events,
    process,
    runtime_diagnostics,
    serve_http,
)
from .seed import generate_events, seed_manifest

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
    "generate_events",
    "health_status",
    "incident_timeline",
    "ingest",
    "metric_labels",
    "minute_metrics",
    "order_lookup",
    "persist_events",
    "process",
    "runtime_diagnostics",
    "seed_manifest",
    "serve_http",
]
