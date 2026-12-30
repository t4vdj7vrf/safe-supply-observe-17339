"""Trace context propagation and clock handling across feeds.

Each order is one trace and each scan is one span. The propagator
stamps parent context onto child spans as an order moves from supplier
to warehouse to carrier, and it owns the two time questions every
other stage asks: what time did this scan really happen, and in what
order did the spans causally occur. Arrival order is evidence about
lateness, never about what happened first.

The starting implementation trusts every stamp at face value and sorts
by arrival, which is exactly how a fast warehouse clock moves receipt
before dispatch in the rebuilt account.
"""

import hashlib
import statistics

from .supply_models import KIND_RANK, KINDS


def corrected_time(event):
    """Event time on the shared virtual clock.

    Baseline behaviour returns the raw stamp. A warehouse running 180
    seconds fast therefore appears to receive goods before the supplier
    dispatched them, and dwell, lateness, and due checks all inherit
    the skew.
    """
    return int(event["occurred_at"])


def arrival_lag_sec(event):
    """Seconds between the scan happening and the scan arriving."""
    return int(event["arrived_at"]) - corrected_time(event)


def trace_id_for(order_id):
    """Stable trace identifier derived from the order identity."""
    digest = hashlib.sha256(("trace:" + str(order_id)).encode("utf-8"))
    return digest.hexdigest()[:32]


def span_id_for(event):
    """Stable span identifier derived from the idempotency key."""
    material = "span:%s:%s" % (event["source"], event["event_id"])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def propagate_context(parent_event, child_event):
    """Stamp trace and parent span context onto a child scan.

    Returns a new mapping; the child event itself is never mutated, so
    a replayed batch propagates identical context every time.
    """
    stamped = dict(child_event)
    stamped["trace_id"] = trace_id_for(child_event["order_id"])
    stamped["span_id"] = span_id_for(child_event)
    if parent_event is None:
        stamped["parent_span_id"] = ""
        stamped["parent_kind"] = ""
    else:
        stamped["parent_span_id"] = span_id_for(parent_event)
        stamped["parent_kind"] = parent_event["kind"]
    return stamped


def causal_key(event):
    """Sort key that places spans in causal order.

    Baseline behaviour keys on arrival time, so a shuffled or backfilled
    scan reorders history. The contract order is causal sequence, then
    clock corrected time, then the fixed kind order.
    """
    return (int(event["arrived_at"]), str(event["event_id"]))


def ingest_key(event):
    """Sort key for the accepted stream leaving ingest."""
    return (int(event["arrived_at"]), str(event["event_id"]))


def order_events(events):
    """Return events in the order the trace builder will consume."""
    return sorted(events, key=causal_key)


def expected_parent_kind(kind):
    """The kind that should precede this kind in a complete trace."""
    rank = KIND_RANK.get(kind)
    if rank is None or rank == 0:
        return ""
    return KINDS[rank - 1]


def clock_skew_profile(events):
    """Median reported clock offset per source and warehouse pair.

    Operators use this to spot the one warehouse whose clock runs fast
    before its stamps poison dwell and due calculations. The median
    keeps a single mis-stamped scan from moving the estimate.
    """
    grouped = {}
    for event in events:
        key = (event.get("source") or "", event.get("warehouse") or "")
        grouped.setdefault(key, []).append(
            int(event.get("clock_offset_sec") or 0)
        )
    profile = []
    for (source, warehouse), offsets in sorted(grouped.items()):
        profile.append(
            {
                "source": source,
                "warehouse": warehouse,
                "samples": len(offsets),
                "median_offset_sec": statistics.median(offsets),
                "max_offset_sec": max(offsets),
                "skewed": statistics.median(offsets) != 0,
            }
        )
    return profile


def context_chain(events):
    """Propagate parent context along one order in causal order."""
    ordered = order_events(events)
    chain = []
    parent = None
    for event in ordered:
        chain.append(propagate_context(parent, event))
        parent = event
    return chain
