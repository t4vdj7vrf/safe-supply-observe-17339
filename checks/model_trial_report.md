# Isolated model trial report

One headless isolated trial was run in the sandbox before delivery.
The trial copy contained only instruction.md and workspace. Tests,
solution patches, checkpoints, and check material were withheld during
the attempt and copied in afterwards only to score it.

The trial strategy fixed the two most visible faults, duplicate
delivery and clock correction, and left trace causality, label
hygiene, conservation, alert versioning, timeline revision, and
snapshot validation at baseline behaviour. Scoring ran 47 tests in
0.078 seconds and the attempt failed with 19 failures and 2 errors,
which is the intended gradient: a shallow fix is clearly separated
from a complete one, and the failure list points at the remaining
invariants rather than at setup friction.

Three boundary ambiguities surfaced while reviewing the trial
failures. Duplicate counting on a full replay includes the duplicates
already inside the seed. Delivery exactly at due_at counts as on time.
Arrival exactly at closed_at belongs to the original revision. All
three are now pinned in instruction.md and covered by named behaviour
tests, so a solver is graded on engineering judgement, not on guessing
unstated boundaries. Machine readable detail is in
checks/model_trial_log.jsonl.
