#!/usr/bin/env bash
# Apply a solution to the workspace. By default the reference patch
# repairs each stage module in place. With ALT=1 the alternative patch
# applies instead: an immutable event log rebuild with exact rational
# SLO arithmetic. The unified diff is applied by an embedded pure
# Python applier, so a slim offline image without external diff
# tooling can still run this script. Both paths are idempotent on a
# clean starting workspace.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="${1:-$ROOT/workspace}"
if [ "${ALT:-0}" = "1" ]; then
  PATCH="$ROOT/solution/alt_impl.patch"
  LABEL="alternative implementation"
else
  PATCH="$ROOT/solution/reference.patch"
  LABEL="reference solution"
fi
python3 - "$PATCH" "$TARGET" <<'PYEOF'
import re
import sys
from pathlib import Path

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

def clean(raw):
    raw = raw.strip().split("\t")[0]
    if raw == "/dev/null":
        return None
    parts = Path(raw).parts
    rel = Path(*parts[1:]) if len(parts) > 1 else Path(raw)
    if rel.parts and rel.parts[0] == "workspace":
        rel = Path(*rel.parts[1:])
    if rel.is_absolute() or ".." in rel.parts:
        raise SystemExit("unsafe diff path: %s" % raw)
    return rel

def parse(text):
    lines = text.splitlines()
    files = []
    i = 0
    while i < len(lines):
        if not lines[i].startswith("--- "):
            i += 1
            continue
        old_path = clean(lines[i][4:])
        new_path = clean(lines[i + 1][4:])
        i += 2
        hunks = []
        while i < len(lines):
            match = HUNK.match(lines[i])
            if not match:
                break
            old_start = int(match.group(1))
            old_count = int(match.group(2) or "1")
            new_count = int(match.group(4) or "1")
            i += 1
            body = []
            old_seen = new_seen = 0
            while old_seen < old_count or new_seen < new_count:
                line = lines[i]
                i += 1
                if line.startswith("\\"):
                    continue
                tag = line[:1] if line else " "
                content = line[1:] if line else ""
                body.append((tag, content))
                if tag in (" ", "-"):
                    old_seen += 1
                if tag in (" ", "+"):
                    new_seen += 1
            hunks.append((old_start, body))
        files.append((old_path, new_path, hunks))
    return files

def apply_patch(patch_path, target_root):
    target_root = Path(target_root)
    for old_path, new_path, hunks in parse(Path(patch_path).read_text(encoding="utf-8")):
        rel = new_path or old_path
        dest = target_root / rel
        original = dest.read_text(encoding="utf-8").splitlines() if dest.exists() else []
        # Idempotency: if the new side already matches, leave it alone.
        result = list(original)
        offset = 0
        already = True
        check_offset = 0
        for old_start, body in hunks:
            old_lines = [c for tag, c in body if tag in (" ", "-")]
            new_lines = [c for tag, c in body if tag in (" ", "+")]
            start = old_start - 1 + check_offset
            if result[start:start + len(new_lines)] != new_lines:
                already = False
                break
            check_offset += len(new_lines) - len(old_lines)
        if already and hunks:
            continue
        for old_start, body in hunks:
            old_lines = [c for tag, c in body if tag in (" ", "-")]
            new_lines = [c for tag, c in body if tag in (" ", "+")]
            start = old_start - 1 + offset
            if result[start:start + len(old_lines)] != old_lines:
                raise SystemExit("patch context mismatch in %s near line %d" % (rel, old_start))
            result[start:start + len(old_lines)] = new_lines
            offset += len(new_lines) - len(old_lines)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("\n".join(result) + "\n", encoding="utf-8")

if __name__ == "__main__":
    apply_patch(sys.argv[1], sys.argv[2])
PYEOF
echo "$LABEL applied to $TARGET"
