"""Negative controls: plausible shortcuts that must be rejected.

Each control starts from the reference modules and removes one
invariant. The behaviour suite must fail for every control, which is
the evidence that grading separates a full solution from a shortcut.
Control patches are kept under checks/controls for inspection.
"""

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "checks"))
from apply_patch import apply_patch  # noqa: E402

CONTROLS = [('arrival_order_trace',
  'trace_propagator.py',
  'Trace nodes sorted by arrival instead of causal sequence.',
  '    return (\n'
  '        int(event["causal_seq"]),\n'
  '        corrected_time(event),\n'
  '        KIND_RANK[event["kind"]],\n'
  '        str(event["event_id"]),\n'
  '    )',
  '    return (int(event["arrived_at"]), str(event["event_id"]))'),
 ('drop_late_backfill',
  'pipeline.py',
  'Late events discarded at ingest instead of revising the timeline.',
  '        seen.add(key)\n        accepted.append(event)',
  '        seen.add(key)\n'
  '        if int(event["arrived_at"]) - _corrected_time(event) > 86400:\n'
  '            continue\n'
  '        accepted.append(event)'),
 ('high_cardinality_labels',
  'pii_redactor.py',
  'SKU and store promoted into metric labels.',
  'LOW_CARDINALITY_LABELS = ("kind", "warehouse", "carrier", "supplier")',
  'LOW_CARDINALITY_LABELS = ("kind", "warehouse", "carrier", "supplier", "sku", "store")'),
 ('no_dedupe_replay',
  'pipeline.py',
  'Every redelivery counted again, so replay inflates quantities.',
  '        if key in seen:\n            duplicates += 1\n            continue',
  '        if key in seen:\n            duplicates += 1')]


def reference_sources(workdir):
    workspace = workdir / "workspace"
    shutil.copytree(ROOT / "workspace", workspace)
    apply_patch(str(ROOT / "solution" / "reference.patch"), str(workspace))
    base = workspace / "supply_observe"
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(base.glob("*.py"))
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None)
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        workdir = pathlib.Path(tmp)
        sources = reference_sources(workdir)
        for name, filename, description, old, new in CONTROLS:
            source = sources.get(filename, "")
            if old not in source:
                rows.append({"control": name, "file": filename,
                             "rejected": False, "note": "anchor not found"})
                continue
            case = workdir / name
            shutil.copytree(ROOT / "workspace", case / "workspace")
            shutil.copytree(ROOT / "tests", case / "tests")
            apply_patch(str(ROOT / "solution" / "reference.patch"),
                        str(case / "workspace"))
            target = case / "workspace" / "supply_observe" / filename
            target.write_text(source.replace(old, new, 1), encoding="utf-8")
            env = {
                key: value for key, value in os.environ.items()
                if key not in ("REQUIRE_LIVE_INFRA", "PGHOST", "REDIS_HOST",
                               "API_BASE_URL")
            }
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            run = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "discover",
                 "-s", "tests"],
                cwd=str(case), capture_output=True, text=True, timeout=120,
                env=env,
            )
            tail = (run.stderr or run.stdout).strip().splitlines()
            rows.append({
                "control": name,
                "file": filename,
                "description": description,
                "rejected": run.returncode != 0,
                "suite_tail": tail[-1] if tail else "",
            })
            print("control %s rejected=%s %s"
                  % (name, run.returncode != 0, tail[-1] if tail else ""))
    report = {
        "controls": len(rows),
        "rejected": sum(1 for row in rows if row["rejected"]),
        "results": rows,
    }
    out_path = None
    if args.out_dir:
        out_dir = pathlib.Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "negative_controls.json"
    elif args.out:
        out_path = pathlib.Path(args.out)
    if out_path is not None:
        out_path.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
    print("negative_controls controls=%d rejected=%d"
          % (report["controls"], report["rejected"]))
    return 0 if report["controls"] >= 4 and report["rejected"] == report["controls"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
