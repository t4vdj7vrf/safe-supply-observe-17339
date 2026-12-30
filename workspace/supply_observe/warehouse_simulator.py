"""Deterministic warehouse and carrier feed simulator.

Reviewers need streams with known fault windows, not hand waved
examples. The simulator builds supplier, warehouse, and carrier scans
from named profiles: a warehouse clock running fast, a carrier bulk
resend repeating pickup scans, and delivery scans backfilling days
after the fact. Everything derives from a fixed seed and a virtual
clock, so a scenario replays byte for byte and its expected account
can be computed by hand.
"""

import random
from dataclasses import dataclass

from .supply_models import KIND_SOURCE, KINDS

BASE_TIME = 1767225600


@dataclass(frozen=True)
class WarehouseProfile:
    """One warehouse node in the simulated network."""

    warehouse: str
    clock_offset_sec: int = 0
    dwell_sec: int = 3600
    late_delivery_every: int = 0


@dataclass(frozen=True)
class CarrierProfile:
    """One carrier with its retry behaviour."""

    carrier: str
    duplicate_pickup_every: int = 0
    duplicate_copies: int = 3
    transit_sec: int = 3600


def simulate_order(index, warehouse, carrier, supplier, start, pace_sec=3600):
    """Six custody scans for one order under the given profiles."""
    order_id = "ord-%04d" % (1000 + index)
    due_at = start + 6 * 3600
    received = 100
    reserved = 80 if index % 4 == 0 else 100
    quantities = {
        "po_confirmed": received,
        "asn_sent": received,
        "warehouse_received": received,
        "inventory_reserved": reserved,
        "carrier_pickup": reserved,
        "delivered": reserved - 5 if index % 6 == 0 else reserved,
    }
    events = []
    for step, kind in enumerate(KINDS):
        true_time = start + step * pace_sec
        source = KIND_SOURCE[kind]
        offset = (
            warehouse.clock_offset_sec if source == "warehouse-feed" else 0
        )
        arrived = true_time + 120
        if (
            kind == "delivered"
            and warehouse.late_delivery_every
            and index % warehouse.late_delivery_every == 0
        ):
            arrived = true_time + 2 * 86400
        event = {
            "source": source,
            "event_id": "ev-%04d-%d" % (index, step),
            "order_id": order_id,
            "kind": kind,
            "occurred_at": true_time + offset,
            "arrived_at": arrived,
            "causal_seq": step + 1,
            "qty": quantities[kind],
            "sku": "sku-%03d" % (index % 17),
            "store": "store-%02d" % (index % 9),
            "supplier": supplier,
            "warehouse": warehouse.warehouse,
            "carrier": carrier.carrier,
            "clock_offset_sec": offset,
            "due_at": due_at,
        }
        events.append(event)
        if (
            kind == "carrier_pickup"
            and carrier.duplicate_pickup_every
            and index % carrier.duplicate_pickup_every == 0
        ):
            for repeat in range(carrier.duplicate_copies):
                clone = dict(event)
                clone["arrived_at"] = arrived + 900 * (repeat + 1)
                events.append(clone)
    return events


def simulate_network(seed=17339, orders=40, skew_sec=180, duplicate_every=5):
    """The reference scenario: three warehouses, one clock fast."""
    warehouses = (
        WarehouseProfile("wh-a", late_delivery_every=11),
        WarehouseProfile("wh-b", clock_offset_sec=skew_sec,
                         late_delivery_every=11),
        WarehouseProfile("wh-c", late_delivery_every=11),
    )
    carriers = (
        CarrierProfile("carrier-one", duplicate_pickup_every=duplicate_every),
        CarrierProfile("carrier-two", duplicate_pickup_every=duplicate_every),
    )
    suppliers = ("sup-north", "sup-east", "sup-south", "sup-west")
    events = []
    for index in range(orders):
        pace = 5400 if index % 7 == 0 else 3600
        events.extend(
            simulate_order(
                index,
                warehouses[index % len(warehouses)],
                carriers[index % len(carriers)],
                suppliers[index % len(suppliers)],
                BASE_TIME + index * 5400,
                pace_sec=pace,
            )
        )
    random.Random(seed).shuffle(events)
    return events


def scenario_inventory(events):
    """Fault windows present in a simulated stream, counted plainly."""
    seen = set()
    duplicates = 0
    skewed = 0
    late = 0
    for event in events:
        key = (event["source"], event["event_id"])
        if key in seen:
            duplicates += 1
        seen.add(key)
        if event.get("clock_offset_sec"):
            skewed += 1
        if event["arrived_at"] - event["occurred_at"] > 86400:
            late += 1
    return {
        "events": len(events),
        "distinct_events": len(seen),
        "duplicate_deliveries": duplicates,
        "skewed_stamps": skewed,
        "late_arrivals": late,
    }
