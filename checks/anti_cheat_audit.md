# Anti-cheat audit

Scope checked before delivery, with evidence in this directory.

Solve container isolation: the Dockerfile copies only requirements and
workspace into the image. Tests, solution, checkpoints, milestones,
and checks are absent from the solve filesystem, and docker-compose
mounts nothing into the solve service. Only the verify profile mounts
the package, read only.

Workspace hygiene: tests/test_anti_cheat.py scans every workspace
source file and fails if it references grader material, opens files,
touches the network, reads a wall clock, or hardcodes seed order ids
or the seed hash. The scan runs as part of the normal suite, so both
the reference and the alternative implementation pass it.

Answer hardcoding: grading uses a second seed with different skew and
duplicate parameters alongside the public seed. A solution that
memorises public counts fails the generalisation test, and the
checksum is computed over the rebuilt account rather than stored.

Shortcut controls: checks/negative_controls.py removes one invariant
at a time from the reference, covering arrival order traces, dropped
late backfills, high cardinality labels, and replay without dedupe.
Every control must be rejected by the suite, and the control patches
are kept under checks/controls for inspection.

Data provenance: all events are synthetic and reproducible from the
seed manifest hash. No real customer data, credential, or internal
account name appears anywhere in the package.
