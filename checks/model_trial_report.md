# Isolated baseline trial report

One headless isolated trial was run in the sandbox before delivery.
The trial copy contained only instruction.md and workspace. Tests,
solution patches, checkpoints, and check material were withheld during
the attempt and copied in afterwards only to score it.

The trial scored the untouched starting workspace, which is the
gradient floor every solver attempt must climb from. Scoring ran 62
tests in 0.127 seconds and the attempt failed with 31 failures and 1
errors, which is the intended separation: arrival order traces, raw
clock stamps, open label and log gates, silent conservation breaks,
unversioned burn alerts, absorbed backfills, and unvalidated snapshots
are each caught by named tests. The full log is checks/nop_check.out
and the machine readable record is checks/model_trial_log.jsonl.

Four boundary ambiguities surfaced while reviewing the trial failures.
Duplicate counting on a full replay includes the duplicates already
inside the seed. Delivery exactly at due_at counts as on time. Arrival
exactly at closed_at belongs to the original revision. Log payloads
strip SKU, store, order, and event identifiers while keeping low
cardinality fields readable. All four are pinned in instruction.md and
covered by named behaviour and module tests, so a solver is graded on
engineering judgement, not on guessing unstated boundaries.
