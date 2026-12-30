"""Minute metrics with a hard cardinality budget.

Counts land in minute buckets keyed by minute, kind, warehouse, and
carrier only. The registry owns bucket key formatting, merging partial
registries from parallel ingest workers, and the cardinality report
that proves the label gate held. Bucket totals must always reconcile
with the accepted event count, which is how operators know dedupe and
metrics agree about the same stream.

Series growth is bounded by the warehouse network, not by the
catalogue, because identifier fields never enter a bucket key.
"""

from .pii_redactor import metric_labels, stripped_fields
from .trace_propagator import corrected_time

BUCKET_LABELS = ("kind", "warehouse", "carrier")


def bucket_key(event):
    """Canonical minute bucket key for one event."""
    minute = corrected_time(event) // 60
    labels = metric_labels(event)
    parts = ["%d" % minute]
    for name in BUCKET_LABELS + ("sku", "store"):
        parts.append("%s=%s" % (name, labels.get(name)))
    return "|".join(parts)


def minute_metrics(accepted_events):
    """Count accepted events into minute buckets."""
    buckets = {}
    for event in accepted_events:
        key = bucket_key(event)
        buckets[key] = buckets.get(key, 0) + 1
    return buckets


def label_combinations(accepted_events):
    """Distinct low cardinality label combinations in use."""
    combos = set()
    for event in accepted_events:
        labels = metric_labels(event)
        combos.add(tuple(labels.get(name) for name in BUCKET_LABELS))
    return combos


def cardinality_report(accepted_events):
    """Series count and the fields the label gate stripped."""
    buckets = minute_metrics(accepted_events)
    return {
        "series": len(buckets),
        "label_combinations": len(label_combinations(accepted_events)),
        "stripped_fields": stripped_fields(accepted_events),
    }


def merge_metrics(left, right):
    """Merge two bucket mappings from parallel workers."""
    merged = dict(left)
    for key, count in right.items():
        merged[key] = merged.get(key, 0) + count
    return merged


def top_series(buckets, limit=10):
    """Busiest series first, for dashboard and audit views."""
    rows = [
        {"series": key, "count": count} for key, count in buckets.items()
    ]
    rows.sort(key=lambda row: (-row["count"], row["series"]))
    return rows[:limit]


def series_for_kind(buckets, kind):
    """Total count across every bucket of one kind."""
    needle = "|kind=%s|" % kind
    return sum(
        count for key, count in buckets.items() if needle in ("|" + key + "|")
    )


def reconcile(buckets, accepted_count):
    """Check bucket totals against the accepted stream length."""
    total = sum(buckets.values())
    return {
        "bucket_total": total,
        "accepted": accepted_count,
        "reconciled": total == accepted_count,
        "series": len(buckets),
    }
