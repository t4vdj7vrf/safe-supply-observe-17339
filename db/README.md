# Database environment

The compose stack runs Postgres 16.4 beside the solver and api
services. On first start the database applies every script in
db/init in filename order: 001_schema.sql creates the event, trace,
metric, alert, revision, and snapshot tables plus the trace, minute
metric, and conservation views, and 002_reference_data.sql registers
the synthetic warehouses, carriers, and suppliers, including the 180
second clock offset at wh-b. This directory holds the single copy of
the DDL in the package. Every statement uses IF NOT EXISTS or ON
CONFLICT, so reapplying the init scripts is safe.

Identity in supply_events is the pair (source, event_id). Corrected
time is a generated column, occurred_at minus clock_offset_sec, so
the database and the pipeline share one clock correction definition.
The pipeline writes through the pinned pg8000 driver in
storage_pg.PostgresRepository whenever PGHOST is present, inside one
transaction per batch, closing cursor and connection on every path.

The database publishes no host port and sits on the internal compose
network. Local synthetic data uses trust authentication inside that
network only; no credential is stored in this repository.
