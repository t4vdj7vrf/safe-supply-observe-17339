"""Anomaly correlation across traces, ledger, and lateness.

Single signals mislead. A long dwell at one warehouse, a missing
reservation scan, and a conservation break on the same order usually
share one root cause, so the correlator groups trace anomalies,
ledger violations, and late backfills into incidents with a plain
language hint. It consumes rebuilt traces, which means its quality is
bounded by trace quality, so dwell and lateness signals reconcile
with the traces operators already read.
"""

DWELL_ANOMALY_SEC = 1800


def _incident(order_id, signal, detail, hint):
    return {
        "order_id": order_id,
        "signal": signal,
        "detail": detail,
        "root_cause_hint": hint,
    }


def correlate(traces, conservation_result, dwell_threshold_sec=DWELL_ANOMALY_SEC):
    """Group every anomaly signal into per order incidents."""
    incidents = []
    for order_id in sorted(traces):
        trace = traces[order_id]
        for node in trace["nodes"]:
            if node["dwell_sec"] > dwell_threshold_sec:
                incidents.append(
                    _incident(
                        order_id,
                        "long_dwell",
                        "%s dwell %ds at %s"
                        % (node["kind"], node["dwell_sec"], node["warehouse"]),
                        "custody waited at %s after %s"
                        % (node["warehouse"] or "an unnamed node", node["kind"]),
                    )
                )
            if node["late"]:
                incidents.append(
                    _incident(
                        order_id,
                        "late_backfill",
                        "%s arrived more than a day after it happened"
                        % node["kind"],
                        "feed retry or offline scanner backfill",
                    )
                )
        if trace["missing_kinds"]:
            incidents.append(
                _incident(
                    order_id,
                    "missing_kinds",
                    "missing %s" % ", ".join(trace["missing_kinds"]),
                    "scan never emitted or feed dropped the stage",
                )
            )
    for violation in conservation_result.get("violations", []):
        incidents.append(
            _incident(
                violation["order_id"],
                "conservation",
                "broken relation %s" % violation["relation"],
                "quantity scan inflated or duplicated custody stage",
            )
        )
    incidents.sort(key=lambda row: (row["order_id"], row["signal"], row["detail"]))
    return incidents


def incidents_by_signal(incidents):
    """Count incidents per signal for the operations review."""
    counts = {}
    for incident in incidents:
        counts[incident["signal"]] = counts.get(incident["signal"], 0) + 1
    return counts


def orders_with_multiple_signals(incidents):
    """Orders carrying more than one distinct signal, worst first."""
    signals = {}
    for incident in incidents:
        signals.setdefault(incident["order_id"], set()).add(incident["signal"])
    rows = [
        {"order_id": order_id, "signals": sorted(names)}
        for order_id, names in signals.items()
        if len(names) > 1
    ]
    rows.sort(key=lambda row: (-len(row["signals"]), row["order_id"]))
    return rows


def dwell_stats(traces):
    """Dwell distribution summary across every span in the fleet."""
    dwells = [
        node["dwell_sec"] for trace in traces.values() for node in trace["nodes"]
    ]
    if not dwells:
        return {"spans": 0, "max_dwell_sec": 0, "mean_dwell_sec": 0.0}
    return {
        "spans": len(dwells),
        "max_dwell_sec": max(dwells),
        "mean_dwell_sec": sum(dwells) / len(dwells),
    }
