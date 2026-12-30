"""Postgres storage adapter and validated snapshot store.

The compose environment runs a real Postgres beside the solver. This
module owns the schema, the parameterised statements, and the adapter
contract, using only the standard library: a driver is injected by the
deployment, so no copyleft database driver is pinned or vendored. An
in memory repository honours the same contract for offline unit work,
which keeps local tests and the container path on one semantics.

Snapshot rollback lives here too. Only a validated snapshot may become
a rollback target, and rollback hands back a deep copy. Baseline
behaviour saves whatever it is given, validated or not, so a failed
batch can overwrite the last good account.
"""

import copy
from dataclasses import dataclass

from .errors import StorageError, UnknownSnapshot, UnvalidatedSnapshot
from .supply_models import idempotency_key

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS supply_events (
    source TEXT NOT NULL,
    event_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN (
        'po_confirmed', 'asn_sent', 'warehouse_received',
        'inventory_reserved', 'carrier_pickup', 'delivered')),
    occurred_at BIGINT NOT NULL,
    arrived_at BIGINT NOT NULL,
    causal_seq INTEGER NOT NULL,
    clock_offset_sec INTEGER NOT NULL DEFAULT 0,
    corrected_at BIGINT GENERATED ALWAYS AS
        (occurred_at - clock_offset_sec) STORED,
    qty INTEGER NOT NULL DEFAULT 0 CHECK (qty >= 0),
    sku TEXT NOT NULL DEFAULT '',
    store TEXT NOT NULL DEFAULT '',
    supplier TEXT NOT NULL DEFAULT '',
    warehouse TEXT NOT NULL DEFAULT '',
    carrier TEXT NOT NULL DEFAULT '',
    due_at BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (source, event_id)
);
CREATE INDEX IF NOT EXISTS supply_events_order_idx
    ON supply_events (order_id, causal_seq, corrected_at);
CREATE INDEX IF NOT EXISTS supply_events_minute_idx
    ON supply_events ((corrected_at / 60), kind, warehouse, carrier);
CREATE TABLE IF NOT EXISTS order_traces (
    order_id TEXT PRIMARY KEY,
    complete BOOLEAN NOT NULL,
    missing_kinds TEXT[] NOT NULL DEFAULT '{}',
    first_corrected_at BIGINT NOT NULL,
    last_corrected_at BIGINT NOT NULL,
    checksum TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS metric_buckets (
    minute BIGINT NOT NULL,
    kind TEXT NOT NULL,
    warehouse TEXT NOT NULL,
    carrier TEXT NOT NULL,
    event_count BIGINT NOT NULL CHECK (event_count >= 0),
    PRIMARY KEY (minute, kind, warehouse, carrier)
);
CREATE TABLE IF NOT EXISTS slo_alerts (
    rule_version TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('page', 'ticket')),
    burn_rate DOUBLE PRECISION NOT NULL,
    late_order_ids TEXT[] NOT NULL DEFAULT '{}',
    evaluated_at BIGINT NOT NULL,
    PRIMARY KEY (rule_version, evaluated_at, severity)
);
CREATE TABLE IF NOT EXISTS incident_revisions (
    order_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 1),
    closed_at BIGINT NOT NULL,
    backfilled_event_ids TEXT[] NOT NULL DEFAULT '{}',
    nodes JSONB NOT NULL,
    PRIMARY KEY (order_id, revision)
);
CREATE TABLE IF NOT EXISTS snapshots (
    name TEXT PRIMARY KEY,
    validated BOOLEAN NOT NULL,
    checksum TEXT NOT NULL,
    payload JSONB NOT NULL,
    saved_at BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS warehouses (
    warehouse TEXT PRIMARY KEY,
    clock_offset_sec INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS carriers (
    carrier TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS suppliers (
    supplier TEXT PRIMARY KEY
);
CREATE OR REPLACE VIEW order_trace_view AS
SELECT order_id, kind, event_id, causal_seq, corrected_at, arrived_at,
       arrived_at - corrected_at > 86400 AS late, qty, warehouse, carrier
FROM supply_events;
CREATE OR REPLACE VIEW minute_metric_view AS
SELECT corrected_at / 60 AS minute, kind, warehouse, carrier,
       COUNT(*) AS event_count
FROM supply_events
GROUP BY corrected_at / 60, kind, warehouse, carrier;
"""

INSERT_EVENT_SQL = (
    "INSERT INTO supply_events (source, event_id, order_id, kind, "
    "occurred_at, arrived_at, causal_seq, clock_offset_sec, qty, sku, "
    "store, supplier, warehouse, carrier, due_at) VALUES "
    "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (source, event_id) DO NOTHING"
)
FETCH_ORDER_SQL = (
    "SELECT source, event_id, order_id, kind, occurred_at, arrived_at, "
    "causal_seq, clock_offset_sec, qty, sku, store, supplier, warehouse, "
    "carrier, due_at FROM supply_events WHERE order_id = %s "
    "ORDER BY causal_seq, corrected_at, event_id"
)
UPSERT_SNAPSHOT_SQL = (
    "INSERT INTO snapshots (name, validated, checksum, payload) VALUES "
    "(%s, %s, %s, %s) ON CONFLICT (name) DO UPDATE SET "
    "validated = EXCLUDED.validated, checksum = EXCLUDED.checksum, "
    "payload = EXCLUDED.payload"
)
EVENT_COLUMNS = (
    "source", "event_id", "order_id", "kind", "occurred_at", "arrived_at",
    "causal_seq", "clock_offset_sec", "qty", "sku", "store", "supplier",
    "warehouse", "carrier", "due_at",
)


@dataclass(frozen=True)
class PostgresConfig:
    """Connection settings; credentials arrive from the deployment."""

    host: str = "db"
    port: int = 5432
    database: str = "supply_observe"
    user: str = "observer"
    sslmode: str = "disable"

    def __post_init__(self):
        if not self.host or not self.database or not self.user:
            raise StorageError("host, database, and user are required")
        if not 1 <= int(self.port) <= 65535:
            raise StorageError("port must lie in [1, 65535]")
        if self.sslmode not in ("disable", "prefer", "require"):
            raise StorageError("unsupported sslmode %r" % (self.sslmode,))

    def describe(self):
        return "postgres://%s@%s:%d/%s" % (
            self.user, self.host, self.port, self.database
        )


def insert_params(event):
    """Positional parameters for INSERT_EVENT_SQL, in column order."""
    values = []
    for column in EVENT_COLUMNS:
        value = event.get(column)
        if column in ("occurred_at", "arrived_at", "causal_seq",
                      "clock_offset_sec", "qty", "due_at"):
            values.append(int(value or 0))
        else:
            values.append(str(value or ""))
    return tuple(values)


def migration_plan():
    """Ordered schema steps the compose init scripts apply."""
    return [
        {"step": 1, "name": "core tables and indexes", "sql": SCHEMA_SQL},
        {"step": 2, "name": "reference warehouses carriers suppliers",
         "sql": "INSERT INTO warehouses (warehouse, clock_offset_sec) "
                "VALUES ('wh-a', 0), ('wh-b', 180), ('wh-c', 0) "
                "ON CONFLICT (warehouse) DO NOTHING;"},
    ]


class InMemoryRepository:
    """Offline repository with the same contract as the Postgres one."""

    def __init__(self):
        self._events = {}
        self._snapshots = {}

    def insert_events(self, events):
        """Insert scans idempotently; redelivery changes nothing."""
        inserted = 0
        duplicates = 0
        for event in events:
            key = idempotency_key(event)
            if key in self._events:
                duplicates += 1
                continue
            self._events[key] = copy.deepcopy(event)
            inserted += 1
        return {"inserted": inserted, "duplicates": duplicates}

    def fetch_order_events(self, order_id):
        rows = [
            copy.deepcopy(event)
            for event in self._events.values()
            if event["order_id"] == order_id
        ]
        rows.sort(
            key=lambda e: (
                int(e["causal_seq"]),
                int(e["occurred_at"]) - int(e.get("clock_offset_sec") or 0),
                e["event_id"],
            )
        )
        return rows

    def count_events(self):
        return len(self._events)

    def order_ids(self):
        return sorted({event["order_id"] for event in self._events.values()})


class SnapshotStore:
    """Named snapshots with validated save and deep copy rollback."""

    def __init__(self):
        self._snapshots = {}

    def save(self, name, payload, validated=True):
        self._snapshots[name] = copy.deepcopy(payload)
        return name

    def rollback(self, name):
        if name not in self._snapshots:
            raise UnknownSnapshot(name)
        return copy.deepcopy(self._snapshots[name])

    def names(self):
        return sorted(self._snapshots)

    def describe(self):
        return {
            "snapshots": self.names(),
            "count": len(self._snapshots),
        }
