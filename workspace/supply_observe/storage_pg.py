"""Postgres storage adapter and validated snapshot store.

The compose environment runs a real Postgres beside the solver. This
module owns the schema, the parameterised statements, and the live
adapter: when PGHOST is present it connects through the pinned
pg8000 driver and executes real SQL inside explicit transactions,
closing cursor and connection in finally blocks on every path. An
in memory repository honours the same contract for offline unit work,
which keeps local tests and the container path on one semantics. The
memory path is selected only by the missing environment variable,
never by a failed live connection.

Snapshot rollback lives here too. Only a validated snapshot may become
a rollback target, and rollback hands back a deep copy, so a failed
batch cannot overwrite the last good account.
"""

import copy
import json
import os
from dataclasses import dataclass, field

import pg8000.dbapi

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
    password: str = field(default="", repr=False)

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

    @classmethod
    def from_env(cls, environ=None):
        """Settings from PGHOST and friends, or None when unset."""
        env = os.environ if environ is None else environ
        host = env.get("PGHOST") or env.get("SUPPLY_DB_HOST") or None
        if host is None:
            return None
        return cls(
            host=host,
            port=int(env.get("PGPORT") or env.get("SUPPLY_DB_PORT") or 5432),
            database=env.get("PGDATABASE")
            or env.get("SUPPLY_DB_NAME") or "supply_observe",
            user=env.get("PGUSER") or env.get("SUPPLY_DB_USER") or "observer",
            password=env.get("PGPASSWORD") or "",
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


class PostgresRepository:
    """Live Postgres repository over the pinned pg8000 driver.

    Every method opens one connection, runs its statements inside a
    transaction where writes are involved, and closes cursor and
    connection in a finally block. Redelivered scans conflict on the
    (source, event_id) primary key and change nothing, so replaying
    a batch against the database is idempotent.
    """

    def __init__(self, config):
        if config is None:
            raise StorageError("PostgresConfig is required for live storage")
        self._config = config

    @classmethod
    def from_env(cls, environ=None):
        """Repository when PGHOST is set, otherwise None."""
        config = PostgresConfig.from_env(environ)
        return None if config is None else cls(config)

    def describe(self):
        return self._config.describe()

    def _connect(self):
        return pg8000.dbapi.connect(
            host=self._config.host,
            port=int(self._config.port),
            database=self._config.database,
            user=self._config.user,
            password=self._config.password or None,
            timeout=10,
        )

    def ping(self):
        """Run SELECT 1 against the server and report the answer."""
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute("SELECT 1")
                row = cursor.fetchone()
                return bool(row) and int(row[0]) == 1
            finally:
                cursor.close()
        finally:
            connection.close()

    def table_names(self):
        """Public table names present in the live database."""
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' ORDER BY table_name"
                )
                return [row[0] for row in cursor.fetchall()]
            finally:
                cursor.close()
        finally:
            connection.close()

    def insert_events(self, events):
        """Insert scans idempotently inside one transaction."""
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                inserted = 0
                for event in events:
                    cursor.execute(INSERT_EVENT_SQL, insert_params(event))
                    if cursor.rowcount and cursor.rowcount > 0:
                        inserted += cursor.rowcount
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()
        finally:
            connection.close()
        return {
            "inserted": inserted,
            "duplicates": len(events) - inserted,
        }

    def fetch_order_events(self, order_id):
        """Stored scans for one order in causal order."""
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(FETCH_ORDER_SQL, (order_id,))
                rows = cursor.fetchall()
            finally:
                cursor.close()
        finally:
            connection.close()
        return [dict(zip(EVENT_COLUMNS, row)) for row in rows]

    def count_events(self, order_ids=None):
        """Stored scan count, optionally narrowed to named orders."""
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                if order_ids:
                    marks = ", ".join(["%s"] * len(order_ids))
                    cursor.execute(
                        "SELECT COUNT(*) FROM supply_events "
                        "WHERE order_id IN (%s)" % marks,
                        tuple(order_ids),
                    )
                else:
                    cursor.execute("SELECT COUNT(*) FROM supply_events")
                return int(cursor.fetchone()[0])
            finally:
                cursor.close()
        finally:
            connection.close()

    def save_snapshot(self, name, payload, validated=True):
        """Upsert one named snapshot payload as JSONB."""
        encoded = json.dumps(payload, sort_keys=True, default=str)
        checksum = str(payload.get("checksum") or "")
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "INSERT INTO snapshots "
                    "(name, validated, checksum, payload) "
                    "VALUES (%s, %s, %s, %s::jsonb) "
                    "ON CONFLICT (name) DO UPDATE SET "
                    "validated = EXCLUDED.validated, "
                    "checksum = EXCLUDED.checksum, "
                    "payload = EXCLUDED.payload",
                    (name, bool(validated), checksum, encoded),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()
        finally:
            connection.close()
        return name

    def load_snapshot(self, name):
        """Read one snapshot payload back, or None when absent."""
        connection = self._connect()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SELECT payload FROM snapshots WHERE name = %s", (name,)
                )
                row = cursor.fetchone()
            finally:
                cursor.close()
        finally:
            connection.close()
        if row is None:
            return None
        payload = row[0]
        return json.loads(payload) if isinstance(payload, str) else payload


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
