# Milestones and checkpoints

M1, 12 hours, event contract and seed freeze. The schema, idempotency
key, causal ordering rule, and dirty data inventory are frozen first,
because every later stage consumes them. Checkpoint: checkpoints/m1
records the schema notes hash and the seed manifest hash.

M2, 16 hours, ingest and trace rebuild. Dedupe, clock correction, dwell
computation, late flags, and snapshot rollback land here. Checkpoint:
checkpoints/m2 records that replaying a batch twice yields the identical
checksum and that a killed batch leaves the last snapshot intact.

M3, 14 hours, metrics, alerts, and grading. Minute buckets with label
hygiene, conservation, SLO burn, versioned alerts, the behaviour tests,
the nop baseline, and the alternative implementation. Checkpoint:
checkpoints/m3 records reference and alternative green with nop failing.

M4, 12 hours, mutation, trial, and audit. Mutants, negative controls,
the isolated model trial, the anti-cheat audit, the dependency graph,
and the checksum manifest. Checkpoint: checkpoints/m4 records the
top level verification command passing offline in one run.

The four stages total 54 hours. milestones/trace.jsonl carries one line
per stage with start and end timestamps, wait_ms, and token counts, so a
reviewer can audit the long horizon shape of the work.
