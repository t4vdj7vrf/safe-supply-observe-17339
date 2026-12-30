#!/usr/bin/env bash
# Top level offline verification for the supply observability task.
# Proves, in throwaway copies, that the untouched baseline fails, the
# reference and alternative patches pass from a clean starting state
# through both solve.sh modes, shortcut controls are rejected, at
# least 28 mutants are killed at a rate of at least 0.88, milestone
# checkpoints replay, the expanded starting engineering and the
# Postgres compose environment are present, the licence, punctuation,
# and secret scans are clean, the seed manifest reproduces, and the
# checksum manifest matches. No network and no external diff tooling.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-python3}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
failures=0

note() { echo "verify: $1"; }
bad() { echo "verify: FAIL $1"; failures=$((failures + 1)); }

run_suite() {
  # $1 label, $2 patch path or none, $3 expect pass or fail
  label="$1"; patch_path="$2"; expect="$3"
  case_dir="$WORK/$label"
  mkdir -p "$case_dir"
  cp -r "$ROOT/workspace" "$ROOT/tests" "$case_dir/"
  if [ "$patch_path" != "none" ]; then
    if ! "$PY" "$ROOT/checks/apply_patch.py" "$patch_path" "$case_dir/workspace"; then
      bad "$label patch did not apply"
      return
    fi
  fi
  if (cd "$case_dir" && "$PY" -m unittest discover -s tests > suite.out 2>&1); then
    outcome=pass
  else
    outcome=fail
  fi
  tail_line="$(tail -n 3 "$case_dir/suite.out" | head -n 1)"
  note "$label outcome=$outcome expected=$expect $tail_line"
  if [ "$outcome" != "$expect" ]; then
    bad "$label expected $expect"
    tail -n 20 "$case_dir/suite.out"
  fi
}

run_suite nop none fail
run_suite oracle "$ROOT/solution/reference.patch" pass
run_suite alt "$ROOT/solution/alt_impl.patch" pass

# Both solve.sh modes must land on a passing suite from a clean copy.
for mode in reference alternative; do
  case_dir="$WORK/solve-$mode"
  mkdir -p "$case_dir"
  cp -r "$ROOT/workspace" "$ROOT/tests" "$ROOT/solution" "$case_dir/"
  if [ "$mode" = "alternative" ]; then
    ALT=1 bash "$case_dir/solution/solve.sh" "$case_dir/workspace" > "$case_dir/solve.out" 2>&1
  else
    bash "$case_dir/solution/solve.sh" "$case_dir/workspace" > "$case_dir/solve.out" 2>&1
  fi
  if [ $? -ne 0 ]; then
    bad "solve.sh $mode did not apply"
    tail -n 20 "$case_dir/solve.out"
  elif (cd "$case_dir" && "$PY" -m unittest discover -s tests > suite.out 2>&1); then
    note "solve.sh $mode outcome=pass"
  else
    bad "solve.sh $mode suite failed"
    tail -n 20 "$case_dir/suite.out"
  fi
done

if "$PY" "$ROOT/checks/negative_controls.py" --out "$WORK/negative_controls.json"; then
  note "negative controls all rejected"
else
  bad "negative controls"
fi

if "$PY" "$ROOT/checks/mutation_runner.py" --out "$WORK/mutation_report.json"; then
  note "mutation gate passed"
else
  bad "mutation gate"
fi

if "$PY" "$ROOT/checks/milestone_replay.py" --out "$WORK/milestones_report.json"; then
  note "milestone replay passed"
else
  bad "milestone replay"
fi

# Seed determinism and manifest agreement.
if PYTHONPATH="$ROOT/workspace" "$PY" - "$ROOT" <<'PYEOF'
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(sys.argv[1]) / "workspace"))
from supply_observe.seed import seed_manifest

root = pathlib.Path(sys.argv[1])
recorded = json.loads((root / "data" / "seed_manifest.json").read_text())
fresh = seed_manifest()
assert recorded == fresh, "seed manifest drift"
assert fresh["synthetic"] is True
print("verify: seed manifest reproduces events=%d sha256=%s"
      % (fresh["events"], fresh["sha256"][:16]))
PYEOF
then
  note "seed manifest ok"
else
  bad "seed manifest"
fi

# Licence scan: pinned requirements and the SPDX inventory must stay
# free of copyleft components.
if "$PY" - "$ROOT" <<'PYEOF'
import json
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
denylist = ["gpl", "agpl", "lgpl", "mpl", "sspl", "psycopg2", "mysqlclient", "certifi"]
requirements = (root / "requirements.txt").read_text().lower()
for needle in denylist:
    assert needle not in requirements, "copyleft pin %s" % needle
inventory = json.loads((root / "checks" / "spdx_inventory.json").read_text())
assert inventory["copyleft_components"] == []
for component in inventory["components"]:
    spdx = component["spdx"].lower()
    for needle in ("gpl", "agpl", "lgpl", "mpl-", "sspl"):
        assert needle not in spdx, component
assert (root / "LICENSE").is_file()
assert (root / "NOTICE_AND_PROVENANCE.md").is_file()
print("verify: spdx scan clean components=%d" % len(inventory["components"]))
PYEOF
then
  note "spdx scan ok"
else
  bad "spdx scan"
fi

# Expanded starting engineering, database environment, image boundary,
# banned punctuation, and secret hygiene.
if "$PY" - "$ROOT" <<'PYEOF'
import pathlib
import re
import sys

root = pathlib.Path(sys.argv[1])
base = root / "workspace" / "supply_observe"
sources = [p for p in base.iterdir() if p.suffix in (".py", ".sql")]
src_bytes = sum(p.stat().st_size for p in sources)
assert len(sources) >= 15, "starting modules %d" % len(sources)
assert src_bytes >= 42000, "starting source bytes %d" % src_bytes
for name in ("supply_models.py", "trace_propagator.py", "span_collector.py",
             "structured_logger.py", "pii_redactor.py", "slo_evaluator.py",
             "alert_router.py", "anomaly_correlator.py",
             "warehouse_simulator.py", "query_api.py", "storage_pg.py",
             "schema.sql"):
    assert (base / name).is_file(), "missing module %s" % name
compose = (root / "docker-compose.yml").read_text()
assert "postgres:16-alpine" in compose
assert "docker-entrypoint-initdb.d" in compose
assert "pg_isready" in compose
assert (root / "db" / "init" / "001_schema.sql").is_file()
assert (root / "db" / "init" / "002_reference_data.sql").is_file()
assert (root / "db" / "migrations" / "001_supply_observability.sql").is_file()
schema = (root / "db" / "init" / "001_schema.sql").read_text()
assert "PRIMARY KEY (source, event_id)" in schema
dockerfile = (root / "Dockerfile").read_text()
assert "COPY workspace /workspace" in dockerfile
assert "COPY fixtures/instruction.md" in dockerfile
for forbidden in ("COPY tests", "COPY solution", "COPY checkpoints",
                  "COPY checks", "COPY milestones"):
    assert forbidden not in dockerfile, forbidden
banned_chars = [chr(code) for code in (0x2013, 0x2014, 0x2022, 0x2190, 0x2192)]
bold_label = re.compile(r"\*\*[^*\n]+:\*\*")
secret_patterns = [
    re.compile(r"(api[_-]?key|access[_-]?token|client[_-]?secret)\s*[:=]\s*['\"][^'\"]+['\"]", re.I),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile("adoption" + "_url"),
    re.compile(r"password\s*[:=]\s*['\"][^'\"]+['\"]", re.I),
]
scanned = 0
for path in root.rglob("*"):
    if not path.is_file():
        continue
    if ".git" in path.parts or "__pycache__" in path.parts:
        continue
    if path.suffix not in (".py", ".md", ".yml", ".yaml", ".json", ".jsonl",
                           ".sql", ".sh", ".txt", ".patch", ".out", ""):
        continue
    if path.name == "checksums.sha256":
        continue
    text = path.read_text(encoding="utf-8", errors="strict")
    scanned += 1
    for char in banned_chars:
        assert char not in text, "banned punctuation in %s" % path
    assert not bold_label.search(text), "bold label list in %s" % path
    for pattern in secret_patterns:
        assert not pattern.search(text), "secret pattern in %s" % path
print("verify: structure ok src_files=%d src_bytes=%d scanned=%d"
      % (len(sources), src_bytes, scanned))
PYEOF
then
  note "structure and hygiene ok"
else
  bad "structure and hygiene"
fi

# Committed evidence logs must be present.
for log in nop_check.out oracle_check.out alt_check.out anti_cheat_controls.out; do
  if [ -s "$ROOT/checks/$log" ]; then
    note "evidence log checks/$log present"
  else
    bad "missing evidence log checks/$log"
  fi
done

# Checksum manifest, verified in Python so the check does not depend
# on any particular coreutils build.
if "$PY" - "$ROOT" <<'PYEOF'
import hashlib
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
manifest = root / "checks" / "checksums.sha256"
checked = 0
for line in manifest.read_text().splitlines():
    if not line.strip():
        continue
    expected, rel = line.split(None, 1)
    rel = rel.strip().lstrip("*")
    actual = hashlib.sha256((root / rel).read_bytes()).hexdigest()
    assert actual == expected, "checksum drift in %s" % rel
    checked += 1
print("verify: checksums ok files=%d" % checked)
PYEOF
then
  note "checksums ok"
else
  bad "checksums"
fi

if [ "$failures" -eq 0 ]; then
  echo "VERIFY OK"
  exit 0
fi
echo "VERIFY FAILED failures=$failures"
exit 1
