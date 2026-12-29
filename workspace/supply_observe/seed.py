"""Deterministic synthetic supply chain events.

Four suppliers, three warehouses, two carriers, a virtual clock, and
three planted fault windows: a carrier bulk resend that repeats pickup
scans, a warehouse clock running 180 seconds fast, and delivery scans
that backfill two days after the fact. Everything is generated from a
fixed seed so two runs produce byte identical streams.
"""

import hashlib
import json
import random

KINDS = (
    "po_confirmed",
    "asn_sent",
    "warehouse_received",
    "inventory_reserved",
    "carrier_pickup",
    "delivered",
)
SOURCES = {
    "po_confirmed": "supplier-feed",
    "asn_sent": "supplier-feed",
    "warehouse_received": "warehouse-feed",
    "inventory_reserved": "warehouse-feed",
    "carrier_pickup": "carrier-feed",
    "delivered": "carrier-feed",
}
SUPPLIERS = ("sup-north", "sup-east", "sup-south", "sup-west")
WAREHOUSES = ("wh-a", "wh-b", "wh-c")
CARRIERS = ("carrier-one", "carrier-two")
BASE_TIME = 1767225600


def generate_events(seed=17339, orders=40, skew_sec=180, duplicate_every=5):
    rng = random.Random(seed)
    events = []
    for index in range(orders):
        order_id = "ord-%04d" % (1000 + index)
        supplier = SUPPLIERS[index % len(SUPPLIERS)]
        warehouse = WAREHOUSES[index % len(WAREHOUSES)]
        carrier = CARRIERS[index % len(CARRIERS)]
        sku = "sku-%03d" % (index % 17)
        store = "store-%02d" % (index % 9)
        start = BASE_TIME + index * 5400
        due_at = start + 6 * 3600
        received = 100
        reserved = 80 if index % 4 == 0 else 100
        picked = reserved
        delivered_qty = picked - 5 if index % 6 == 0 else picked
        quantities = {
            "po_confirmed": received,
            "asn_sent": received,
            "warehouse_received": received,
            "inventory_reserved": reserved,
            "carrier_pickup": picked,
            "delivered": delivered_qty,
        }
        # Every seventh order misses its delivery promise.
        pace = 5400 if index % 7 == 0 else 3600
        for step, kind in enumerate(KINDS):
            true_time = start + step * pace
            offset = skew_sec if warehouse == "wh-b" and SOURCES[kind] == "warehouse-feed" else 0
            arrived = true_time + 120
            if kind == "delivered" and index % 11 == 0:
                arrived = true_time + 2 * 86400
            event = {
                "source": SOURCES[kind],
                "event_id": "ev-%04d-%d" % (index, step),
                "order_id": order_id,
                "kind": kind,
                "occurred_at": true_time + offset,
                "arrived_at": arrived,
                "causal_seq": step + 1,
                "qty": quantities[kind],
                "sku": sku,
                "store": store,
                "supplier": supplier,
                "warehouse": warehouse,
                "carrier": carrier,
                "clock_offset_sec": offset,
                "due_at": due_at,
            }
            events.append(event)
            if kind == "carrier_pickup" and duplicate_every and index % duplicate_every == 0:
                for repeat in range(3):
                    clone = dict(event)
                    clone["arrived_at"] = arrived + 900 * (repeat + 1)
                    events.append(clone)
    rng.shuffle(events)
    return events


def seed_manifest(seed=17339, orders=40):
    events = generate_events(seed=seed, orders=orders)
    canonical = json.dumps(events, sort_keys=True, separators=(",", ":"))
    kinds = {}
    for event in events:
        kinds[event["kind"]] = kinds.get(event["kind"], 0) + 1
    return {
        "seed": seed,
        "orders": orders,
        "events": len(events),
        "kinds": kinds,
        "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "suppliers": len(SUPPLIERS),
        "warehouses": len(WAREHOUSES),
        "carriers": len(CARRIERS),
        "skew_sec": 180,
        "synthetic": True,
    }


if __name__ == "__main__":
    print(json.dumps(seed_manifest(), indent=2, sort_keys=True))
