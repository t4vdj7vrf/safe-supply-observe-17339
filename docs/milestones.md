# Milestones and checkpoints

M1, 12 hours, event contract, schema, and seed freeze. The event
contract, idempotency key, causal ordering rule, Postgres schema, and
dirty data inventory are frozen first, because every later stage
consumes them. Checkpoint: checkpoints/m1 records the instruction and
seed manifest hashes.

M2, 16 hours, ingest and trace rebuild. Dedupe, clock correction,
dwell computation, late flags, redacted logging, and snapshot rollback
land here. Checkpoint: checkpoints/m2 records that replaying a batch
twice yields the identical checksum and that a failed batch leaves the
last snapshot intact.

M3, 14 hours, metrics, alerts, and grading. Minute buckets with label
hygiene, conservation, SLO burn, versioned alerts, anomaly correlation,
the behaviour and module tests, the baseline failure, and the
alternative implementation. Checkpoint: checkpoints/m3 records
reference and alternative green with the baseline failing.

M4, 12 hours, mutation, controls, and audit. Mutants, negative
controls, the isolated baseline trial, the anti-cheat audit, the
dependency graph, and the checksum manifest. Checkpoint:
checkpoints/m4 records the top level verification command passing
offline in one run.

The four stages total 54 planned hours. milestones/trace.jsonl carries
one measured line per stage from the local verification runs, with the
stage timestamp, measured wait_ms, and a run summary naming the checks
that stage executed, so a reviewer can audit the shape of the work
against real logs in checks/.
