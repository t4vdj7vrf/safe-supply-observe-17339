# Anti-cheat audit

Scope checked before delivery, with evidence in this directory.

Solve container isolation: the Dockerfile copies only the starting
workspace and fixtures/instruction.md into the image and installs
nothing. Tests, solution patches, checkpoints, milestones, and checks
are absent from the solve filesystem, and docker-compose mounts
nothing into the solve service. Only the verify profile mounts the
package, read only. The Postgres service publishes no host port and
holds synthetic data only.

Workspace hygiene: tests/test_anti_cheat.py scans every workspace
source file and fails if it references grading material, opens files,
touches the network, reads a wall clock, or hardcodes seed order ids
or the seed hash. The scan runs as part of the normal suite, so both
the reference and the alternative implementation pass it.
checks/verify.sh additionally scans the whole package for banned
punctuation and secret shaped strings.

Answer hardcoding: grading uses a second seed with different skew and
duplicate parameters alongside the public seed, plus module tests over
redaction, anomaly correlation, query reconciliation, the simulator,
and the storage contract. A solution that memorises public counts
fails the generalisation test, and the checksum is computed over the
rebuilt account rather than stored.

Shortcut controls: checks/negative_controls.py removes one invariant
at a time from the reference modules, covering arrival order traces,
dropped late backfills, high cardinality labels, and replay without
dedupe. Every control must be rejected by the suite, and the control
patches are kept under checks/controls for inspection. Semantic
mutation over the reference modules is gated at 28 mutants and a kill
rate of at least 0.88 in checks/mutation_runner.py.

Data provenance: all events are synthetic and reproducible from the
seed manifest hash. No real customer data, credential, or internal
account name appears anywhere in the package.
