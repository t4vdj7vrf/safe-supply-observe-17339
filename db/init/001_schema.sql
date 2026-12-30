-- Supply chain observability schema for Postgres 16.
-- The compose init scripts apply this DDL before the solver starts.
-- Identity is the pair (source, event_id), so a redelivered scan is a
-- conflict that changes nothing. Corrected time is a generated column,
-- which keeps clock correction in exactly one definition.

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
CREATE INDEX IF NOT EXISTS supply_events_late_idx
    ON supply_events (order_id)
    WHERE arrived_at - corrected_at > 86400;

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

CREATE OR REPLACE VIEW conservation_view AS
SELECT order_id,
       SUM(qty) FILTER (WHERE kind = 'warehouse_received') AS received,
       SUM(qty) FILTER (WHERE kind = 'inventory_reserved') AS reserved,
       SUM(qty) FILTER (WHERE kind = 'carrier_pickup') AS picked,
       SUM(qty) FILTER (WHERE kind = 'delivered') AS delivered
FROM supply_events
GROUP BY order_id;
