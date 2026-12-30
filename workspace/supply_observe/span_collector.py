"""Span collection: rebuild one trace per order from accepted scans.

The collector groups accepted events by order, orders the spans, and
derives the facts operators read off a trace: dwell between scans,
which scans arrived as late backfills, which kinds never showed up,
and whether the order completed. It consumes the accepted stream from
ingest, so dedupe and validation decisions made there flow straight
into trace shape.

Baseline behaviour appends spans in arrival order with zero dwell and
no late flags, which hides both the skewed warehouse window and the
two day delivery backfill.
"""

from .supply_models import KINDS, LATE_THRESHOLD_SEC
from .trace_propagator import corrected_time, order_events


def _node(event):
    return {
        "kind": event["kind"],
        "event_id": event["event_id"],
        "source": event["source"],
        "causal_seq": int(event["causal_seq"]),
        "corrected_at": corrected_time(event),
        "arrived_at": int(event["arrived_at"]),
        "qty": int(event.get("qty") or 0),
        "warehouse": event.get("warehouse") or "",
        "carrier": event.get("carrier") or "",
        "supplier": event.get("supplier") or "",
        "dwell_sec": 0,
        "late": False,
    }


def collect_traces(accepted_events):
    """Build the trace mapping from an accepted, deduped stream."""
    grouped = {}
    for event in accepted_events:
        grouped.setdefault(event["order_id"], []).append(event)
    traces = {}
    for order_id in sorted(grouped):
        ordered = order_events(grouped[order_id])
        nodes = [_node(event) for event in ordered]
        present = {node["kind"] for node in nodes}
        traces[order_id] = {
            "order_id": order_id,
            "nodes": nodes,
            "complete": "delivered" in present,
            "missing_kinds": [kind for kind in KINDS if kind not in present],
            "late_event_ids": [
                node["event_id"] for node in nodes if node["late"]
            ],
            "first_corrected_at": nodes[0]["corrected_at"] if nodes else 0,
            "last_corrected_at": nodes[-1]["corrected_at"] if nodes else 0,
        }
    return traces


def dwell_histogram(traces, bucket_sec=3600):
    """Count spans by dwell bucket, for spotting where orders wait."""
    histogram = {}
    for trace in traces.values():
        for node in trace["nodes"]:
            bucket = (node["dwell_sec"] // bucket_sec) * bucket_sec
            histogram[bucket] = histogram.get(bucket, 0) + 1
    return {str(bucket): histogram[bucket] for bucket in sorted(histogram)}


def slowest_spans(traces, limit=10):
    """The spans with the longest dwell, worst first."""
    rows = []
    for order_id, trace in traces.items():
        for node in trace["nodes"]:
            rows.append(
                {
                    "order_id": order_id,
                    "kind": node["kind"],
                    "event_id": node["event_id"],
                    "dwell_sec": node["dwell_sec"],
                    "warehouse": node["warehouse"],
                }
            )
    rows.sort(key=lambda row: (-row["dwell_sec"], row["order_id"]))
    return rows[:limit]


def trace_summary(traces):
    """Fleet level rollup operators scan before drilling into orders."""
    total = len(traces)
    complete = sum(1 for trace in traces.values() if trace["complete"])
    late_nodes = sum(
        1 for trace in traces.values() for node in trace["nodes"] if node["late"]
    )
    missing = {}
    for trace in traces.values():
        for kind in trace["missing_kinds"]:
            missing[kind] = missing.get(kind, 0) + 1
    return {
        "orders": total,
        "complete": complete,
        "incomplete": total - complete,
        "late_nodes": late_nodes,
        "missing_by_kind": missing,
        "late_threshold_sec": LATE_THRESHOLD_SEC,
    }
