#!/usr/bin/env bash
# Top level verification for the supply observability task.
# Proves, in throwaway copies, that the untouched baseline fails, the
# reference and alternative patches pass from a clean starting state
# through both solve.sh modes, shortcut controls are rejected, at
# least 30 mutants are killed at a rate of at least 0.95, milestone
# checkpoints replay, the compliance scan finds no orphan module,
# duplicate file, or spoiler comment, the licence, punctuation, and
# secret scans are clean, the seed manifest reproduces, and the
# checksum manifest matches. When REQUIRE_LIVE_INFRA=1, as in the
# compose verify service, every suite copy also runs the live
# integration tests against the real Postgres and Redis, with an
# HTTP listener started from that copy so the served behaviour is
# the behaviour under test, and the compose api health is checked
# separately first.
set -u
export PYTHONDONTWRITEBYTECODE=1
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-python3}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
failures=0
port_counter=18100

note() { echo "verify: $1"; }
bad() { echo "verify: FAIL $1"; failures=$((failures + 1)); }

# Compose api health, checked against the real api service before
# any throwaway copy starts its own listener.
if [ "${REQUIRE_LIVE_INFRA:-0}" = "1" ] && [ -n "${API_BASE_URL:-}" ]; then
  if "$PY" -B - "$API_BASE_URL" <<'PYEOF'
import json
import sys
import urllib.request
with urllib.request.urlopen(sys.argv[1] + "/health", timeout=10) as resp:
    health = json.loads(resp.read().decode("utf-8"))
assert health["status"] == "ok", health
assert health["checks"]["postgres"] == "ok", health
assert health["checks"]["redis"] == "ok", health
print("verify: compose api health ok")
PYEOF
  then
    note "compose api health ok"
  else
    bad "compose api health"
  fi
fi

run_case_suite() {
  # $1 label, $2 case dir, $3 expect pass or fail
  label="$1"; case_dir="$2"; expect="$3"
  server_pid=""
  api_url="${API_BASE_URL:-}"
  if [ "${REQUIRE_LIVE_INFRA:-0}" = "1" ]; then
    port_counter=$((port_counter + 1))
    api_url="http://127.0.0.1:$port_counter"
    (cd "$case_dir" && PYTHONPATH="$case_dir/workspace${PYTHONPATH:+:$PYTHONPATH}" \
      API_HOST=127.0.0.1 API_PORT="$port_counter" \
      "$PY" -B -m supply_observe.http_service \
      > "$case_dir/server.out" 2>&1) &
    server_pid=$!
    if ! "$PY" -B - "$api_url" <<'PYEOF'
import sys
import time
import urllib.request
deadline = time.time() + 30
while time.time() < deadline:
    try:
        with urllib.request.urlopen(sys.argv[1] + "/health", timeout=3) as resp:
            if resp.status == 200:
                raise SystemExit(0)
    except SystemExit:
        raise
    except Exception:
        time.sleep(0.5)
raise SystemExit(1)
PYEOF
    then
      bad "$label live http listener did not become healthy"
      tail -n 20 "$case_dir/server.out"
    fi
  fi
  if (cd "$case_dir" && API_BASE_URL="$api_url" \
      "$PY" -B -m unittest discover -s tests > suite.out 2>&1); then
    outcome=pass
  else
    outcome=fail
  fi
  if [ -n "$server_pid" ]; then
    kill "$server_pid" 2>/dev/null
    wait "$server_pid" 2>/dev/null
  fi
  tail_line="$(tail -n 3 "$case_dir/suite.out" | head -n 1)"
  note "$label outcome=$outcome expected=$expect $tail_line"
  if [ "$outcome" != "$expect" ]; then
    bad "$label expected $expect"
    tail -n 20 "$case_dir/suite.out"
  fi
}

run_suite() {
  # $1 label, $2 patch path or none, $3 expect pass or fail
  label="$1"; patch_path="$2"; expect="$3"
  case_dir="$WORK/$label"
  mkdir -p "$case_dir"
  cp -r "$ROOT/workspace" "$ROOT/tests" "$case_dir/"
  if [ "$patch_path" != "none" ]; then
    if ! "$PY" -B "$ROOT/checks/apply_patch.py" "$patch_path" "$case_dir/workspace"; then
      bad "$label patch did not apply"
      return
    fi
  fi
  run_case_suite "$label" "$case_dir" "$expect"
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
  else
    run_case_suite "solve-$mode" "$case_dir" pass
  fi
done

if "$PY" -B "$ROOT/checks/negative_controls.py" --out-dir "$WORK"; then
  note "negative controls all rejected"
else
  bad "negative controls"
fi

if "$PY" -B "$ROOT/checks/mutation_runner.py" --out-dir "$WORK"; then
  note "mutation gate passed"
else
  bad "mutation gate"
fi

if "$PY" -B "$ROOT/checks/milestone_replay.py" --out-dir "$WORK"; then
  note "milestone replay passed"
else
  bad "milestone replay"
fi

for stage in m1 m2 m3 m4; do
  if sh "$ROOT/checkpoints/$stage/verify.sh" > "$WORK/checkpoint-$stage.out" 2>&1; then
    note "checkpoint $stage verify ok"
  else
    bad "checkpoint $stage verify"
    tail -n 20 "$WORK/checkpoint-$stage.out"
  fi
done

if "$PY" -B "$ROOT/checks/compliance_scan.py" --out-dir "$WORK"; then
  note "compliance scan ok"
else
  bad "compliance scan"
fi

# Seed determinism and manifest agreement.
if PYTHONPATH="$ROOT/workspace${PYTHONPATH:+:$PYTHONPATH}" "$PY" -B - "$ROOT" <<'PYEOF'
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

# Licence scan: the pinned lockfile and the SPDX inventory must stay
# free of copyleft components, and the direct drivers must be pinned.
if "$PY" -B - "$ROOT" <<'PYEOF'
import json
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
denylist = ["gpl", "agpl", "lgpl", "mpl", "sspl", "psycopg2", "mysqlclient", "certifi"]
lock = (root / "requirements.lock").read_text().lower()
for needle in denylist:
    assert needle not in lock, "copyleft pin %s" % needle
assert "pg8000==1.31.2" in lock
assert "redis==5.2.1" in lock
inventory = json.loads((root / "spdx_inventory.json").read_text())
assert inventory["copyleft_components"] == []
names = {component["name"] for component in inventory["components"]}
for required in ("pg8000", "redis", "scramp", "asn1crypto",
                 "python-dateutil", "six"):
    assert required in names, "spdx inventory missing %s" % required
for component in inventory["components"]:
    spdx = component["spdx"].lower()
    for needle in ("gpl", "agpl", "lgpl", "mpl-", "sspl"):
        assert needle not in spdx, component
assert (root / "LICENSE").is_file()
assert (root / "LICENSE_AND_PROVENANCE.md").is_file()
print("verify: spdx scan clean components=%d" % len(inventory["components"]))
PYEOF
then
  note "spdx scan ok"
else
  bad "spdx scan"
fi

# Banned punctuation and secret hygiene across the package.
if "$PY" -B - "$ROOT" <<'PYEOF'
import pathlib
import re
import sys

root = pathlib.Path(sys.argv[1])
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
                           ".sql", ".sh", ".txt", ".patch", ".out", ".lock", ""):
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
print("verify: hygiene ok scanned=%d" % scanned)
PYEOF
then
  note "hygiene ok"
else
  bad "hygiene"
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
if "$PY" -B - "$ROOT" <<'PYEOF'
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
