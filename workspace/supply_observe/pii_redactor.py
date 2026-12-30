"""Label hygiene and record redaction for logs and metrics.

Metric labels may carry only kind, warehouse, carrier, and supplier.
SKU, store, order, and event identifiers are high cardinality: putting
them in labels explodes the series count, and putting them in log
records leaks operational identifiers into every sink. This module is
the single gate both paths pass through, so the allowlist lives in
exactly one place.

The starting gate is open. Labels keep SKU and store, redaction copies
records verbatim, and the stripped field report claims nothing was
stripped, so the cardinality fault is invisible to operators.
"""

import hashlib
import re

LOW_CARDINALITY_LABELS = ("kind", "warehouse", "carrier", "supplier")
HIGH_CARDINALITY_FIELDS = ("sku", "store", "order_id", "event_id")
IDENTIFIER_FIELDS = HIGH_CARDINALITY_FIELDS + ("trace_id", "span_id")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_LONG_NUMBER = re.compile(r"\b\d{9,}\b")


def metric_labels(event):
    """Labels safe to attach to a metric series for this event."""
    labels = {}
    for name in LOW_CARDINALITY_LABELS + ("sku", "store"):
        value = event.get(name)
        if value is not None:
            labels[name] = value
    return labels


def stripped_fields(events):
    """High cardinality fields present in the stream but kept out."""
    return []


def hash_identifier(value, length=12):
    """One way short hash for correlating records without the raw id."""
    digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()
    return digest[:length]


def mask_value(value):
    """Mask a scalar while keeping its shape recognisable in logs."""
    text = str(value)
    if len(text) <= 2:
        return "*" * len(text)
    return text[:1] + "*" * (len(text) - 2) + text[-1:]


def redact_record(record):
    """Return a copy of a record that is safe to log or export."""
    return dict(record)


def redact_text(text):
    """Scrub addresses and long digit runs out of free text."""
    scrubbed = _EMAIL.sub("[redacted-address]", str(text))
    scrubbed = _LONG_NUMBER.sub("[redacted-number]", scrubbed)
    return scrubbed


def label_cardinality_estimate(events):
    """Distinct label combinations the current gate would emit."""
    combos = set()
    for event in events:
        labels = metric_labels(event)
        combos.add(tuple(sorted(labels.items())))
    return len(combos)


def audit_labels(events):
    """Report label hygiene for a stream in operator terms."""
    present_high = set()
    for event in events:
        for name in HIGH_CARDINALITY_FIELDS:
            if event.get(name) is not None:
                present_high.add(name)
    return {
        "label_combinations": label_cardinality_estimate(events),
        "high_cardinality_present": sorted(present_high),
        "stripped_fields": stripped_fields(events),
        "allowlist": list(LOW_CARDINALITY_LABELS),
    }
