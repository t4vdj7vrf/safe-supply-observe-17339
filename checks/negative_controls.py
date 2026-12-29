"""Negative controls: plausible shortcuts that must be rejected.

Each control starts from the reference pipeline and removes one
invariant. The behaviour suite must fail for every control, which is
the evidence that the grading separates a full solution from a partial
one. Control patches are kept under checks/controls for inspection.
"""

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "checks"))
from apply_patch import apply_patch  # noqa: E402

CONTROLS = [
    ("arrival_order_trace",
     "Trace nodes sorted by arrival instead of causal sequence.",
     """        ordered = sorted(
            order_events,
            key=lambda e: (
                int(e["causal_seq"]),
                corrected_time(e),
                KIND_RANK[e["kind"]],
                e["event_id"],
            ),
        )""",
     """        ordered = sorted(order_events, key=lambda e: int(e["arrived_at"]))"""),
    ("drop_late_backfill",
     "Late events discarded at ingest instead of revising the timeline.",
     """        seen.add(key)
        accepted.append(event)""",
     """        seen.add(key)
        if int(event["arrived_at"]) - corrected_time(event) > LATE_THRESHOLD_SEC:
            continue
        accepted.append(event)"""),
    ("high_cardinality_labels",
     "SKU and store promoted into metric labels and bucket keys.",
     'LOW_CARDINALITY_LABELS = ("kind", "warehouse", "carrier", "supplier")',
     'LOW_CARDINALITY_LABELS = ("kind", "warehouse", "carrier", "supplier", "sku", "store")'),
    ("no_dedupe_replay",
     "Every redelivery counted again, so replay inflates quantities.",
     """        if key in seen:
            duplicates += 1
            continue""",
     """        if key in seen:
            duplicates += 1"""),
]


def reference_source(workdir):
    workspace = workdir / "workspace"
    shutil.copytree(ROOT / "workspace", workspace)
    apply_patch(str(ROOT / "solution" / "reference.patch"), str(workspace))
    return (workspace / "supply_observe" / "pipeline.py").read_text(encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out",
                        default=str(ROOT / "checks" / "negative_controls.json"))
    args = parser.parse_args()
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        workdir = pathlib.Path(tmp)
        source = reference_source(workdir)
        for name, description, old, new in CONTROLS:
            if old not in source:
                rows.append({"control": name, "rejected": False,
                             "note": "anchor not found"})
                continue
            case = workdir / name
            shutil.copytree(ROOT / "workspace", case / "workspace")
            shutil.copytree(ROOT / "tests", case / "tests")
            target = case / "workspace" / "supply_observe" / "pipeline.py"
            target.write_text(source.replace(old, new, 1), encoding="utf-8")
            run = subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                cwd=str(case), capture_output=True, text=True, timeout=120,
            )
            tail = (run.stderr or run.stdout).strip().splitlines()
            rows.append({
                "control": name,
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
    pathlib.Path(args.out).write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("negative_controls controls=%d rejected=%d"
          % (report["controls"], report["rejected"]))
    return 0 if report["controls"] >= 3 and report["rejected"] == report["controls"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
