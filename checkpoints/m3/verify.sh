#!/bin/sh
# M3 checkpoint: reference and alternative patches apply cleanly.
set -u
export PYTHONDONTWRITEBYTECODE=1
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT
python3 -B - "$ROOT" > "$TMP" 2>&1 <<'PYEOF'
import pathlib
import shutil
import subprocess
import sys
import tempfile
root = pathlib.Path(sys.argv[1])
for patch in ("reference.patch", "alt_impl.patch"):
    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp)
        shutil.copytree(root / "workspace", work / "workspace")
        run = subprocess.run(
            ["git", "apply", "--check", str(root / "solution" / patch)],
            cwd=str(work), capture_output=True, text=True,
        )
        assert run.returncode == 0, run.stderr
print("m3 checkpoint ok patches apply")
PYEOF
STATUS=$?
cat "$TMP"
if [ "$STATUS" -ne 0 ]; then
  exit 1
fi
exit 0
