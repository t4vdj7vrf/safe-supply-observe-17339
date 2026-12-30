#!/bin/sh
# M4 checkpoint: compliance scan passes read only.
set -u
export PYTHONDONTWRITEBYTECODE=1
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
TMP=$(mktemp)
OUTDIR=$(mktemp -d)
trap 'rm -f "$TMP"; rm -rf "$OUTDIR"' EXIT
python3 -B "$ROOT/checks/compliance_scan.py" --out-dir "$OUTDIR" > "$TMP" 2>&1
STATUS=$?
cat "$TMP"
if [ "$STATUS" -ne 0 ]; then
  exit 1
fi
exit 0
