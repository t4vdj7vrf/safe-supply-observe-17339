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
config, errors, and storage_pg, with cache_redis for the Redis summary
cache and http_service for the TCP HTTP transport. The pipeline module
is the composition root and calls every supporting module.

The compose environment runs Postgres 16.4 and Redis 7.2 beside the
solver on one internal bridge network, initialised from the single
DDL copy in db/init. The api service serves GET /health, POST
/process, POST /events, and GET /orders/<order_id> from the same
workspace package, probing the database with SELECT 1 and the cache
with PING on every health call. The image contains only
requirements.lock, the starting workspace, db/init, fixtures, and
instruction.md, and installs the pinned pg8000 and redis drivers
from requirements.lock at build time.

Run the whole verification with one command:

    bash checks/verify.sh

Offline it proves the untouched baseline fails, the reference patch
and an independent alternative patch both pass from a clean starting
state through solve.sh and ALT=1 bash solution/solve.sh, four
shortcut controls are rejected, at least 30 mutants are exercised
against the tests with a kill rate of at least 0.95, the M1 to M4
milestone checkpoints replay, the compliance scan finds no orphan
module, duplicate file, or spoiler comment, the licence, punctuation,
and secret scans are clean, and the checksum manifest matches. Under
docker compose run --rm verify the same command also runs the live
integration suite against the real Postgres, Redis, and HTTP
listener for the baseline, reference, and alternative states. Exit
code 0 means every stage passed.

Layout notes for reviewers: checks/ holds the verification entrypoint,
evidence logs, mutation and milestone reports, the compliance scan,
and the anti-cheat audit. LICENSE_AND_PROVENANCE.md and
spdx_inventory.json record origin and licences. solution/ holds
solve.sh plus reference.patch, which repairs each stage module in
place, and alt_impl.patch, which rebuilds the account from an
immutable event log with exact rational SLO arithmetic. milestones/
and checkpoints/ hold the dependency graph and the four checkpoint
records with their verify scripts. db/init holds the only copy of
the database DDL and reference data. Grading material is unreachable
from the solve container filesystem.
