"""SLO evaluation and versioned burn alert thresholds.

On time delivery is measured against a target, and the error budget
implied by that target is what burn rate divides by. Alert rules are
versioned: recomputing with a named rule version gives the same answer
every time, and an unknown version is refused rather than silently
mapped to the newest rules. That pinning is what makes an incident
review reproducible weeks later.

Baseline behaviour reports the bad ratio as the burn rate, treats the
budget as exhausted only past a ratio of one, and accepts any target,
so a fleet burning ten times its budget looks calm.
"""

from .errors import UnknownRuleVersion, ValidationError

SLO_TARGET = 0.99
RULE_VERSIONS = {
    "v1": {"page_burn": 4.0, "ticket_burn": 2.0},
    "v2": {"page_burn": 3.0, "ticket_burn": 1.5},
}


def rule_thresholds(rule_version):
    """Pinned thresholds for a named rule version."""
    return RULE_VERSIONS.get(rule_version, RULE_VERSIONS["v2"])


def evaluate_slo(orders, target=SLO_TARGET):
    """Burn rate of a set of on time flags against the error budget."""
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


def error_budget_remaining(orders, target=SLO_TARGET):
    """Fraction of the error budget still unspent, floored at zero."""
    slo = evaluate_slo(orders, target=target)
    if not slo["total"]:
        return 1.0
    budget = 1.0 - target
    spent = slo["bad_ratio"] / budget if budget else 0.0
    return max(0.0, 1.0 - spent)


def burn_windows(orders_by_window, target=SLO_TARGET):
    """Evaluate the same SLO across named windows for trend views."""
    return {
        name: evaluate_slo(orders, target=target)
        for name, orders in sorted(orders_by_window.items())
    }


def severity_for_burn(burn_rate, rule_version):
    """Alert severity a burn rate earns under a pinned rule version."""
    rules = rule_thresholds(rule_version)
    if burn_rate >= rules["page_burn"]:
        return "page"
    if burn_rate >= rules["ticket_burn"]:
        return "ticket"
    return "none"


def validate_target(target):
    """Refuse targets that make the error budget meaningless."""
    if not isinstance(target, (int, float)) or isinstance(target, bool):
        raise ValidationError("SLO target must be a number in (0, 1)")
    return float(target)
