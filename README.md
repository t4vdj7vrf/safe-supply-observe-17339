# safe-supply-observe

A Harbor task about supply chain observability when supplier, warehouse,
and carrier feeds disagree. Duplicate deliveries, out of order scans, a
fast warehouse clock, late delivery backfills, and metric label
cardinality are the fault modes. The solver rebuilds idempotent ingest,
causal traces, low cardinality minute metrics, quantity conservation,
versioned SLO burn alerts, revised incident timelines, and validated
snapshot rollback in workspace/supply_observe/pipeline.py.

Run the whole offline verification with one command:

    bash checks/verify.sh

It proves the untouched baseline fails, the reference patch and an
independent alternative patch both pass, three partial shortcut controls
are rejected, at least 24 mutants are exercised against the tests, the
M1 to M4 milestone checkpoints replay, the licence scan is clean, and
the checksum manifest matches. Exit code 0 means every stage passed.

Layout notes for reviewers: checks/ holds the verification entrypoint,
logs, mutation and milestone reports, the model trial record, and the
anti-cheat audit. NOTICE_AND_PROVENANCE.md records origin and licences.
solution/ holds solve.sh plus reference.patch and alt_impl.patch.
milestones/ and checkpoints/ hold the dependency graph, trace, and the
four checkpoint records. The solve container image contains only the
workspace, so tests and solutions are unreachable while solving.
