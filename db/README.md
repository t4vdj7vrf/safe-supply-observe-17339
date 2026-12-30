# Database environment

The compose stack runs Postgres 16 beside the solver service. On first
start the database applies every script in db/init in filename order:
001_schema.sql creates the event, trace, metric, alert, revision, and
snapshot tables plus the trace, minute metric, and conservation views,
and 002_reference_data.sql registers the synthetic warehouses, carriers,
and suppliers, including the 180 second clock offset at wh-b.

db/migrations/001_supply_observability.sql carries the same idempotent
DDL for environments that provision the database outside compose. Every
statement uses IF NOT EXISTS or ON CONFLICT, so reapplying a migration
is safe.

Identity in supply_events is the pair (source, event_id). Corrected
time is a generated column, occurred_at minus clock_offset_sec, so the
database and the pipeline share one clock correction definition. The
pipeline itself needs no database driver: storage_pg owns the schema,
the parameterised statements, and an in memory repository with the same
contract for offline work. A deployment that wants live writes injects
a permissively licensed driver; none is pinned in this package.

The database publishes no host port and sits on the internal compose
network. Local synthetic data uses trust authentication inside that
network only; no credential is stored in this repository.
