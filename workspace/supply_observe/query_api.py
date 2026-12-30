"""Read side queries over a processed supply account.

Operators do not read raw pipeline mappings. The query layer answers
the questions an incident review actually asks: which orders are
incomplete, which deliveries ran late, where dwell concentrates, what
the burn alerts say, and how one order travelled. It reads only the
processed result, so every answer reconciles with the checksum that
result carries.
"""

from .anomaly_correlator import correlate, dwell_stats
from .span_collector import slowest_spans, trace_summary


class SupplyQuery:
    """Queries bound to one processed result mapping."""

    def __init__(self, result):
        self._result = result
        self._traces = result.get("traces", {})

    def order_ids(self):
        return sorted(self._traces)

    def trace(self, order_id):
        """One order trace, or None when the order is unknown."""
        return self._traces.get(order_id)

    def incomplete_orders(self):
        """Orders missing at least one custody stage."""
        return [
            order_id
            for order_id in self.order_ids()
            if not self._traces[order_id]["complete"]
        ]

    def late_orders(self):
        """Orders carrying at least one late backfilled scan."""
        return [
            order_id
            for order_id in self.order_ids()
            if self._traces[order_id]["late_event_ids"]
        ]

    def orders_by_warehouse(self, warehouse):
        """Orders that passed through one warehouse node."""
        rows = []
        for order_id in self.order_ids():
            nodes = self._traces[order_id]["nodes"]
            if any(node["warehouse"] == warehouse for node in nodes):
                rows.append(order_id)
        return rows

    def search_orders(self, prefix):
        """Order ids carrying a prefix, for console completion."""
        return [oid for oid in self.order_ids() if oid.startswith(prefix)]

    def paginate(self, order_ids, page=1, page_size=20):
        """One page of order ids with the totals a console renders."""
        if page < 1 or page_size < 1:
            raise ValueError("page and page_size must be positive")
        start = (page - 1) * page_size
        window = list(order_ids)[start:start + page_size]
        return {
            "page": page,
            "page_size": page_size,
            "total": len(order_ids),
            "order_ids": window,
            "has_next": start + page_size < len(order_ids),
        }

    def metrics_for_kind(self, kind):
        """Bucket total for one kind across the metric registry."""
        needle = "|kind=%s|" % kind
        return sum(
            count
            for key, count in self._result.get("metrics", {}).items()
            if needle in ("|" + key + "|")
        )

    def alerts(self, severity=None):
        """Burn alerts, optionally narrowed to one severity."""
        rows = self._result.get("alerts", {}).get("alerts", [])
        if severity is None:
            return list(rows)
        return [row for row in rows if row["severity"] == severity]

    def incidents(self):
        """Correlated anomalies across traces and the ledger."""
        return correlate(
            self._traces, self._result.get("conservation", {"violations": []})
        )

    def summary(self):
        """Headline account for dashboards and incident headers."""
        rollup = trace_summary(self._traces)
        rollup["checksum"] = self._result.get("checksum", "")
        rollup["counts"] = dict(self._result.get("counts", {}))
        rollup["slo"] = dict(self._result.get("slo", {}))
        rollup["dwell"] = dwell_stats(self._traces)
        rollup["slowest"] = slowest_spans(self._traces, limit=5)
        rollup["violations"] = len(
            self._result.get("conservation", {}).get("violations", [])
        )
        return rollup
