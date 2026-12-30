#!/bin/sh
# M2 checkpoint: pipeline entrypoint imports every stage module.
set -u
export PYTHONDONTWRITEBYTECODE=1
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT
PYTHONPATH="$ROOT/workspace${PYTHONPATH:+:$PYTHONPATH}" python3 -B - > "$TMP" 2>&1 <<'PYEOF'
from supply_observe import pipeline
from supply_observe.seed import generate_events
result = pipeline.process(generate_events(orders=2))
assert result["checksum"]
assert result["diagnostics"]["http_routes"]
assert result["diagnostics"]["cache_round_trip"] == result["checksum"]
print("m2 checkpoint ok accepted=%d" % result["counts"]["accepted"])
PYEOF
STATUS=$?
cat "$TMP"
if [ "$STATUS" -ne 0 ]; then
  exit 1
fi
exit 0
