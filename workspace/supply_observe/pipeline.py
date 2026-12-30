"""Baseline observability pipeline over the expanded module set.

The pipeline orchestrates the stages: ingest, trace collection,
metrics, conservation, SLO alerts, incident timelines, and snapshot
rollback. Each stage lives in its own module with real data flowing
between them, and the starting faults are coupled across those module
boundaries. Ingest trusts arrival order and never dedupes, the
propagator trusts raw stamps, the collector reports zero dwell, the
redactor gate is open, the ledger never names a violation, burn rate
is the raw bad ratio, timelines absorb backfills silently, and
snapshots save without validation. Fixing one stage in isolation
leaves the rebuilt account wrong, which is the point of the task.

Public function names and shapes are the contract in instruction.md
and must not change.
"""

import hashlib
import json

from . import alert_router, inventory_ledger, metrics_registry
from . import slo_evaluator, span_collector, timeline_revisions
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
    "incident_timeline",
    "ingest",
    "metric_labels",
    "minute_metrics",
    "process",
]


def corrected_time(event):
    return _corrected_time(event)


def ingest(events):
    """Accept a raw stream from the three feeds.

    Baseline behaviour sorts by arrival and accepts everything,
    including redeliveries and malformed scans, so every downstream
    stage inherits duplicates and dirty data.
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
    return result


def apply_batch(store, name, events):
    """Process a batch and store it as a named snapshot.

    Baseline behaviour stores whatever came out, so a malformed batch
    overwrites the last good snapshot instead of being isolated.
    """
    result = process(events)
    store.save(name, result, validated=True)
    return result
