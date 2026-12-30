#!/bin/sh
# M1 checkpoint: contract files, schema, and seed manifest present.
set -u
export PYTHONDONTWRITEBYTECODE=1
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT
python3 -B - "$ROOT" > "$TMP" 2>&1 <<'PYEOF'
import json
import pathlib
import sys
root = pathlib.Path(sys.argv[1])
assert (root / "instruction.md").is_file()
assert (root / "db" / "init" / "001_schema.sql").is_file()
assert (root / "db" / "init" / "002_reference_data.sql").is_file()
manifest = json.loads((root / "data" / "seed_manifest.json").read_text())
assert manifest["synthetic"] is True
schema = (root / "db" / "init" / "001_schema.sql").read_text()
assert "PRIMARY KEY (source, event_id)" in schema
print("m1 checkpoint ok events=%d" % manifest["events"])
PYEOF
STATUS=$?
cat "$TMP"
if [ "$STATUS" -ne 0 ]; then
  exit 1
fi
exit 0
