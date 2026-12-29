"""Baseline observability pipeline.

This is the starting point handed to the solver. It counts what arrives
in arrival order and trusts every stamp at face value, which is exactly
how the three feeds disagree in production. The task is to replace the
naive behaviour below with the invariants in instruction.md.
"""

import copy
import hashlib
import json

KINDS = (
    "po_confirmed",
    "asn_sent",
    "warehouse_received",
    "inventory_reserved",
    "carrier_pickup",
    "delivered",
)


def corrected_time(event):
    return int(event["occurred_at"])


def ingest(events):
    accepted = sorted(events, key=lambda e: e.get("arrived_at", 0))
    return {
        "events": accepted,
        "accepted": len(accepted),
        "duplicates": 0,
        "rejected": [],
    }


def build_traces(events):
    traces = {}
    for event in ingest(events)["events"]:
        trace = traces.setdefault(
            event["order_id"],
            {"order_id": event["order_id"], "nodes": [], "complete": False},
        )
        trace["nodes"].append(
            {
                "kind": event["kind"],
                "event_id": event["event_id"],
                "corrected_at": corrected_time(event),
                "arrived_at": event["arrived_at"],
                "qty": event.get("qty", 0),
                "dwell_sec": 0,
                "late": False,
            }
        )
    for trace in traces.values():
        kinds = [node["kind"] for node in trace["nodes"]]
        trace["complete"] = "delivered" in kinds
        trace["missing_kinds"] = [k for k in KINDS if k not in kinds]
        trace["late_event_ids"] = []
        trace["first_corrected_at"] = trace["nodes"][0]["corrected_at"]
        trace["last_corrected_at"] = trace["nodes"][-1]["corrected_at"]
    return traces


def metric_labels(event):
    return {
        "kind": event.get("kind"),
        "warehouse": event.get("warehouse"),
        "carrier": event.get("carrier"),
        "supplier": event.get("supplier"),
        "sku": event.get("sku"),
        "store": event.get("store"),
    }


def minute_metrics(events):
    buckets = {}
    for event in ingest(events)["events"]:
        minute = corrected_time(event) // 60
        labels = metric_labels(event)
        key = "%d|kind=%s|warehouse=%s|carrier=%s|sku=%s|store=%s" % (
            minute,
            labels["kind"],
            labels["warehouse"],
            labels["carrier"],
            labels["sku"],
            labels["store"],
        )
        buckets[key] = buckets.get(key, 0) + 1
    return buckets


def cardinality_report(events):
    return {
        "series": len(minute_metrics(events)),
        "label_combinations": len(minute_metrics(events)),
        "stripped_fields": [],
    }


def conservation(events):
    totals = {}
    for event in ingest(events)["events"]:
        row = totals.setdefault(
            event["order_id"],
            {"received": 0, "reserved": 0, "picked": 0, "delivered": 0},
        )
        if event["kind"] == "warehouse_received":
            row["received"] += event.get("qty", 0)
        elif event["kind"] == "inventory_reserved":
            row["reserved"] += event.get("qty", 0)
        elif event["kind"] == "carrier_pickup":
            row["picked"] += event.get("qty", 0)
        elif event["kind"] == "delivered":
            row["delivered"] += event.get("qty", 0)
    return {"orders": totals, "violations": []}


def evaluate_slo(orders, target=0.99):
    total = len(orders)
    bad = sum(1 for order in orders if not order.get("on_time"))
    ratio = bad / total if total else 0.0
    return {
        "total": total,
        "bad": bad,
        "bad_ratio": ratio,
        "burn_rate": ratio,
        "budget_exhausted": ratio > 1,
        "target": target,
    }


def evaluate_alerts(events, rule_version="v2"):
    traces = build_traces(events)
    orders = []
    late = []
    for order_id, trace in traces.items():
        delivered = [n for n in trace["nodes"] if n["kind"] == "delivered"]
        on_time = bool(delivered)
        orders.append({"order_id": order_id, "on_time": on_time})
        if not on_time:
            late.append(order_id)
    slo = evaluate_slo(orders)
    alerts = []
    if slo["burn_rate"] > 0:
        alerts.append(
            {
                "rule_version": rule_version,
                "burn_rate": slo["burn_rate"],
                "severity": "ticket",
                "late_order_ids": sorted(late),
            }
        )
    return {"alerts": alerts, "slo": slo, "rule_version": rule_version}


def incident_timeline(events, order_id, closed_at):
    nodes = [
        {"kind": e["kind"], "event_id": e["event_id"], "corrected_at": corrected_time(e)}
        for e in ingest(events)["events"]
        if e["order_id"] == order_id
    ]
    return {
        "order_id": order_id,
        "closed_at": closed_at,
        "revisions": [{"revision": 1, "nodes": nodes, "backfilled_event_ids": []}],
        "current_revision": 1,
    }


def process(events):
    result = {
        "traces": build_traces(events),
        "metrics": minute_metrics(events),
        "conservation": conservation(events),
        "alerts": evaluate_alerts(events),
        "counts": {"accepted": len(events), "duplicates": 0, "rejected": 0},
    }
    result["slo"] = result["alerts"]["slo"]
    canonical = json.dumps(result, sort_keys=True, default=str)
    result["checksum"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return result


class SnapshotStore:
    def __init__(self):
        self._snapshots = {}

    def save(self, name, payload, validated=True):
        self._snapshots[name] = copy.deepcopy(payload)
        return name

    def rollback(self, name):
        return copy.deepcopy(self._snapshots[name])

    def names(self):
        return sorted(self._snapshots)


def apply_batch(store, name, events):
    result = process(events)
    store.save(name, result, validated=True)
    return result
