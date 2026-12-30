"""Event contract shared by every feed in the supply chain.

A shipment is observed by a supplier, a warehouse, and a carrier. Each
feed stamps its own scans, retries deliveries, and runs on its own
clock, so the contract fixes the fields every event must carry, the
kind vocabulary, and the idempotency key that makes redelivery safe.
Downstream stages import these definitions instead of restating them,
which keeps trace order, metrics, and conservation talking about the
same event shape.
"""

from dataclasses import dataclass, field

from .errors import ValidationError

KINDS = (
    "po_confirmed",
    "asn_sent",
    "warehouse_received",
    "inventory_reserved",
    "carrier_pickup",
    "delivered",
)
KIND_RANK = {kind: rank for rank, kind in enumerate(KINDS)}
KIND_SOURCE = {
    "po_confirmed": "supplier-feed",
    "asn_sent": "supplier-feed",
    "warehouse_received": "warehouse-feed",
    "inventory_reserved": "warehouse-feed",
    "carrier_pickup": "carrier-feed",
    "delivered": "carrier-feed",
}
REQUIRED_FIELDS = (
    "source",
    "event_id",
    "order_id",
    "kind",
    "occurred_at",
    "arrived_at",
    "causal_seq",
)
IDENTITY_FIELDS = ("source", "event_id", "order_id")
TIME_FIELDS = ("occurred_at", "arrived_at", "causal_seq")
QUANTITY_KINDS = {
    "warehouse_received": "received",
    "inventory_reserved": "reserved",
    "carrier_pickup": "picked",
    "delivered": "delivered",
}
LATE_THRESHOLD_SEC = 86400


@dataclass(frozen=True)
class EventRecord:
    """Immutable view of one feed event after contract parsing."""

    source: str
    event_id: str
    order_id: str
    kind: str
    occurred_at: int
    arrived_at: int
    causal_seq: int
    qty: int = 0
    sku: str = ""
    store: str = ""
    supplier: str = ""
    warehouse: str = ""
    carrier: str = ""
    clock_offset_sec: int = 0
    due_at: int = 0
    extras: tuple = field(default_factory=tuple)

    @property
    def idempotency_key(self):
        return (self.source, self.event_id)

    @property
    def kind_rank(self):
        return KIND_RANK.get(self.kind, len(KINDS))

    def to_dict(self):
        row = {
            "source": self.source,
            "event_id": self.event_id,
            "order_id": self.order_id,
            "kind": self.kind,
            "occurred_at": self.occurred_at,
            "arrived_at": self.arrived_at,
            "causal_seq": self.causal_seq,
            "qty": self.qty,
            "sku": self.sku,
            "store": self.store,
            "supplier": self.supplier,
            "warehouse": self.warehouse,
            "carrier": self.carrier,
            "clock_offset_sec": self.clock_offset_sec,
            "due_at": self.due_at,
        }
        row.update(dict(self.extras))
        return row


def idempotency_key(event):
    """Identity of an event: the pair (source, event_id), nothing else."""
    return (event["source"], event["event_id"])


def validate_event(event):
    """Return a rejection reason for a malformed event, else None.

    The starting contract check is deliberately shallow. It confirms a
    mapping arrived with a source stamp and waves everything else
    through, so an unknown kind or a negative quantity reaches the
    trace builder and quietly corrupts quantities downstream. That
    coupling is one of the faults the task asks the solver to close.
    """
    if not isinstance(event, dict):
        return "event is not a mapping"
    if not event.get("source"):
        return "missing source"
    return None


def parse_event(event):
    """Parse a mapping into an EventRecord, refusing malformed input."""
    reason = validate_event(event)
    if reason:
        raise ValidationError(reason)
    known = {
        "source", "event_id", "order_id", "kind", "occurred_at",
        "arrived_at", "causal_seq", "qty", "sku", "store", "supplier",
        "warehouse", "carrier", "clock_offset_sec", "due_at",
    }
    extras = tuple(
        (key, event[key]) for key in sorted(event) if key not in known
    )
    return EventRecord(
        source=str(event.get("source") or ""),
        event_id=str(event.get("event_id") or ""),
        order_id=str(event.get("order_id") or ""),
        kind=str(event.get("kind") or ""),
        occurred_at=int(event.get("occurred_at") or 0),
        arrived_at=int(event.get("arrived_at") or 0),
        causal_seq=int(event.get("causal_seq") or 0),
        qty=int(event.get("qty") or 0),
        sku=str(event.get("sku") or ""),
        store=str(event.get("store") or ""),
        supplier=str(event.get("supplier") or ""),
        warehouse=str(event.get("warehouse") or ""),
        carrier=str(event.get("carrier") or ""),
        clock_offset_sec=int(event.get("clock_offset_sec") or 0),
        due_at=int(event.get("due_at") or 0),
        extras=extras,
    )


def dirty_data_inventory(events):
    """Summarise how dirty a raw stream is before ingest touches it."""
    kinds = {}
    sources = {}
    missing = {name: 0 for name in REQUIRED_FIELDS}
    seen = set()
    duplicates = 0
    for event in events:
        if not isinstance(event, dict):
            continue
        kinds[event.get("kind")] = kinds.get(event.get("kind"), 0) + 1
        sources[event.get("source")] = sources.get(event.get("source"), 0) + 1
        for name in REQUIRED_FIELDS:
            if event.get(name) is None:
                missing[name] += 1
        if event.get("source") and event.get("event_id"):
            key = idempotency_key(event)
            if key in seen:
                duplicates += 1
            seen.add(key)
    return {
        "events": len(events),
        "kinds": kinds,
        "sources": sources,
        "missing_fields": missing,
        "duplicate_deliveries": duplicates,
        "distinct_events": len(seen),
    }
