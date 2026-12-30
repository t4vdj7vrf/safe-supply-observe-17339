"""Quantity conservation ledger across warehouse and carrier scans.

Reserved, picked, and delivered quantities are conserved per order
after dedupe: a warehouse cannot reserve more than it received, a
carrier cannot pick more than was reserved, and nobody can deliver
more than was picked. Partial shipments are legal, so the ledger
checks relations between totals rather than demanding equality. A
violation names the order and the broken relation so an operator can
walk straight to the offending scans.

Baseline behaviour sums the totals and reports no violations ever,
which makes an inflated delivery scan indistinguishable from a
healthy partial shipment.
"""

from .supply_models import QUANTITY_KINDS

RELATIONS = (
    ("reserved", "received", "reserved>received"),
    ("picked", "reserved", "picked>reserved"),
    ("delivered", "picked", "delivered>picked"),
)


def ledger_rows(accepted_events):
    """Per order quantity totals from the accepted stream."""
    totals = {}
    for event in accepted_events:
        row = totals.setdefault(
            event["order_id"],
            {"received": 0, "reserved": 0, "picked": 0, "delivered": 0},
        )
        column = QUANTITY_KINDS.get(event["kind"])
        if column:
            row[column] += int(event.get("qty") or 0)
    return totals


def find_violations(totals):
    """Broken conservation relations, named per order."""
    return []


def conservation(accepted_events):
    """Ledger totals plus every broken relation."""
    totals = ledger_rows(accepted_events)
    return {"orders": totals, "violations": find_violations(totals)}


def balance_deltas(row):
    """Signed gaps between consecutive custody stages for one order."""
    return {
        "received_minus_reserved": row["received"] - row["reserved"],
        "reserved_minus_picked": row["reserved"] - row["picked"],
        "picked_minus_delivered": row["picked"] - row["delivered"],
    }


def orders_with_shortfall(totals):
    """Orders delivered short of what was picked, worst first."""
    rows = []
    for order_id, row in totals.items():
        shortfall = row["picked"] - row["delivered"]
        if shortfall > 0:
            rows.append({"order_id": order_id, "shortfall": shortfall})
    rows.sort(key=lambda item: (-item["shortfall"], item["order_id"]))
    return rows


def ledger_summary(totals):
    """Network wide custody totals for the operations review."""
    summary = {"received": 0, "reserved": 0, "picked": 0, "delivered": 0}
    for row in totals.values():
        for column in summary:
            summary[column] += row[column]
    summary["orders"] = len(totals)
    summary["shortfall_orders"] = len(orders_with_shortfall(totals))
    return summary
