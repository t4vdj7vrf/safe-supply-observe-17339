"""Alert derivation from traces, plus routing and suppression.

Derivation turns rebuilt traces into on time flags: an order is on
time only when its delivered span lands at or before the promised due
time, and an undelivered order counts against the budget. Routing then
decides who hears about an alert, honouring suppression windows so a
known warehouse outage does not page the same team every minute.

Baseline derivation calls any delivered order on time, ignores the due
promise entirely, and emits a ticket for any nonzero burn under any
rule version name, known or not.
"""

from .slo_evaluator import SLO_TARGET, evaluate_slo, rule_thresholds
from .span_collector import collect_traces

DEFAULT_ROUTES = {
    "page": ("supply-oncall", "warehouse-ops"),
    "ticket": ("supply-triage",),
    "none": (),
}


def order_outcomes(accepted_events, traces):
    """On time flag and late identity for every traced order."""
    due_by_order = {}
    for event in accepted_events:
        if event.get("due_at") is not None:
            due_by_order[event["order_id"]] = int(event["due_at"])
    outcomes = []
    late = []
    for order_id in sorted(traces):
        trace = traces[order_id]
        delivered = [
            node for node in trace["nodes"] if node["kind"] == "delivered"
        ]
        on_time = bool(delivered)
        outcomes.append({"order_id": order_id, "on_time": on_time})
        if not on_time:
            late.append(order_id)
    return outcomes, late, due_by_order


def evaluate_alerts(accepted_events, rule_version="v2", target=SLO_TARGET):
    """Versioned burn alerts derived from the accepted stream."""
    traces = collect_traces(accepted_events)
    outcomes, late, _due = order_outcomes(accepted_events, traces)
    slo = evaluate_slo(outcomes, target=target)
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


def route_alerts(alerts, routes=None, suppressions=()):
    """Attach destinations to alerts, honouring suppression windows.

    A suppression is a mapping with severity and reason; a matching
    alert is marked suppressed and routed nowhere, but it stays in the
    output so the audit trail shows what was silenced and why.
    """
    table = dict(DEFAULT_ROUTES)
    if routes:
        table.update(routes)
    suppressed = {row["severity"]: row.get("reason", "") for row in suppressions}
    routed = []
    for alert in alerts:
        severity = alert["severity"]
        row = dict(alert)
        if severity in suppressed:
            row["destinations"] = []
            row["suppressed"] = True
            row["suppression_reason"] = suppressed[severity]
        else:
            row["destinations"] = list(table.get(severity, ()))
            row["suppressed"] = False
            row["suppression_reason"] = ""
        routed.append(row)
    return routed


def escalation_policy(severity):
    """Acknowledgement expectations per severity, in virtual seconds."""
    policies = {
        "page": {"ack_within_sec": 900, "escalate_after_sec": 1800},
        "ticket": {"ack_within_sec": 14400, "escalate_after_sec": 86400},
        "none": {"ack_within_sec": 0, "escalate_after_sec": 0},
    }
    return dict(policies.get(severity, policies["none"]))


def alert_digest(alerts):
    """One line per alert for chat and ticket summaries."""
    lines = []
    for alert in alerts:
        lines.append(
            "%s burn %.2f under %s, %d late order(s)"
            % (
                alert["severity"],
                alert["burn_rate"],
                alert["rule_version"],
                len(alert["late_order_ids"]),
            )
        )
    return lines
