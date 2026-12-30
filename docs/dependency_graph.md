# Dependency graph

Text form of milestones/DAG.json. Each line names a stage and the
stages that must finish before it.

    M1 event contract and schema
    M2 ingest and traces, after M1
    M3 metrics, alerts, tests, after M2 and after M1 seed fixtures
    M4 mutation, controls, audit, after M3
    M2 snapshot rollback feeds M4 recovery checks in verification

Critical path is M1, M2, M3, M4 in order, because trace semantics feed
metrics, metrics feed alerts, and the audit stage mutates the finished
reference. Two pieces can run beside the critical path: seed fixture
writing after M1, and licence inventory drafting at any point before
M4. Nothing in M4 may start before the M3 checkpoint is green, since
mutant results against a moving reference would be meaningless.
