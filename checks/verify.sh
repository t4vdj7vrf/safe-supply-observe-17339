#!/usr/bin/env bash
# Top level offline verification for the supply observability task.
# Proves, in throwaway copies, that the untouched baseline fails, the
# reference and alternative patches pass, shortcut controls are
# rejected, mutants are killed, milestone checkpoints replay, the
# licence scan is clean, the seed manifest reproduces, and the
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
denylist = ["gpl", "agpl", "lgpl", "mpl", "psycopg2", "mysqlclient", "certifi"]
requirements = (root / "requirements.txt").read_text().lower()
for needle in denylist:
    assert needle not in requirements, "copyleft pin %s" % needle
inventory = json.loads((root / "checks" / "spdx_inventory.json").read_text())
assert inventory["copyleft_components"] == []
for component in inventory["components"]:
    spdx = component["spdx"].lower()
    for needle in ("gpl", "agpl", "lgpl", "mpl-"):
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
