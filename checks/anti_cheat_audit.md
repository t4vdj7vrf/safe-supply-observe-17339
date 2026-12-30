# Anti-cheat audit

Scope checked before delivery, with evidence in this directory.

Solve container isolation: the Dockerfile copies only
requirements.lock, the starting workspace, db/init, fixtures, and
instruction.md into the image, and installs the pinned pg8000 and
redis drivers from the lockfile. Tests, solution patches,
checkpoints, milestones, and checks are absent from the solve
filesystem, and docker-compose mounts only the starting source
package into the solve service. Only the verify profile mounts the
package, read only. The database, cache, and api services publish no
host port and hold synthetic data only.

Workspace hygiene: tests/test_anti_cheat.py scans every workspace
source file and fails if it references grading material by path, if
it imports outside the standard library plus pg8000, redis, and the
application package, or if it hardcodes seed order ids or the seed
hash. The scan runs as part of the normal suite, so both the
reference and the alternative implementation pass it.
checks/compliance_scan.py additionally proves zero orphan modules,
zero duplicate files, and zero spoiler comments, and
checks/verify.sh scans the whole package for banned punctuation and
secret shaped strings.

Answer hardcoding: grading uses a second seed with different skew and
duplicate parameters alongside the public seed, plus module tests over
redaction, anomaly correlation, query reconciliation, the simulator,
and the storage contract. Live integration tests verify real
database rows, Redis keys and lifetimes, and HTTP responses with
independent clients. A solution that memorises public counts fails
the generalisation test, and the checksum is computed over the
rebuilt account rather than stored.

Shortcut controls: checks/negative_controls.py removes one invariant
at a time from the reference modules, covering arrival order traces,
dropped late backfills, high cardinality labels, and replay without
dedupe. Every control must be rejected by the suite, and the control
patches are kept under checks/controls for inspection. Semantic
mutation over the reference modules is gated at 30 mutants and a kill
rate of at least 0.95 in checks/mutation_runner.py.

Data provenance: all events are synthetic and reproducible from the
seed manifest hash. No real customer data, credential, or internal
account name appears anywhere in the package.
