# safe-supply-observe

A Harbor task about supply chain observability when supplier, warehouse,
and carrier feeds disagree. Duplicate deliveries, out of order scans, a
fast warehouse clock, late delivery backfills, and metric label
cardinality are the fault modes. The solver rebuilds idempotent ingest,
causal traces, low cardinality minute metrics, quantity conservation,
versioned SLO burn alerts, revised incident timelines, redacted
structured logs, anomaly correlation, and validated snapshot rollback
across the workspace package, whose stages live in supply_models,
trace_propagator, span_collector, structured_logger, pii_redactor,
metrics_registry, inventory_ledger, slo_evaluator, alert_router,
anomaly_correlator, timeline_revisions, warehouse_simulator, query_api,
config, errors, and storage_pg, with the Postgres DDL in schema.sql.

The compose environment runs Postgres 16 beside the solver, initialised
from db/init with the event, trace, metric, alert, revision, and
snapshot tables plus reference warehouse, carrier, and supplier nodes.
The solve image contains only the starting workspace and
fixtures/instruction.md, installs nothing, and builds offline from the
pinned base image. Runtime code uses the Python standard library only,
so no database driver is pinned and no copyleft component is required.

Run the whole offline verification with one command:

    bash checks/verify.sh

It proves the untouched baseline fails, the reference patch and an
independent alternative patch both pass from a clean starting state
through solve.sh and ALT=1 bash solution/solve.sh, four shortcut
controls are rejected, at least 28 mutants are exercised against the
tests with a kill rate of at least 0.88, the M1 to M4 milestone
checkpoints replay, the expanded starting engineering and database
environment are present, the licence, punctuation, and secret scans
are clean, and the checksum manifest matches. Exit code 0 means every
stage passed.

Layout notes for reviewers: checks/ holds the verification entrypoint,
evidence logs, mutation and milestone reports, the isolated trial
record, and the anti-cheat audit. NOTICE_AND_PROVENANCE.md records
origin and licences. solution/ holds solve.sh plus reference.patch,
which repairs each stage module in place, and alt_impl.patch, which
rebuilds the account from an immutable event log with exact rational
SLO arithmetic. milestones/ and checkpoints/ hold the dependency
graph, the measured stage trace, and the four checkpoint records.
db/ holds the init and migration scripts. Grading material is
unreachable from the solve container filesystem.
