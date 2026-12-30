# Dependency graph

Text form of milestones/DAG.json. An arrow reads as must finish before.

    M1 event contract and schema
      -> M2 ingest and traces
           -> M3 metrics, alerts, tests
                -> M4 mutation, controls, audit
      -> M3 seed fixtures for grading
    M2 snapshot rollback
      -> M4 recovery checks in verification

Critical path is M1, M2, M3, M4 in order, because trace semantics feed
metrics, metrics feed alerts, and the audit stage mutates the finished
reference. Two pieces can run beside the critical path: seed fixture
writing after M1, and licence inventory drafting at any point before
M4. Nothing in M4 may start before the M3 checkpoint is green, since
mutant results against a moving reference would be meaningless.
