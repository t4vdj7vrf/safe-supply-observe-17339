"""Semantic mutation runner.

Each mutant is a small, meaning changing edit to the reference pipeline:
a flipped comparison, a dropped dedupe key component, a widened label
set, a moved alert threshold. A mutant is killed when the behaviour
suite fails against it. Results land in checks/mutation_report.json
when run without arguments, or in the path given by --out.
"""

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "checks"))
from apply_patch import apply_patch  # noqa: E402

MUTANTS = [
    ("clock-correction-sign",
     'int(event["occurred_at"]) - int(event.get("clock_offset_sec") or 0)',
     'int(event["occurred_at"]) + int(event.get("clock_offset_sec") or 0)'),
    ("dedupe-key-drops-source",
     'key = (event["source"], event["event_id"])',
     'key = (event["event_id"],)'),
    ("duplicate-count-frozen",
     "duplicates += 1",
     "duplicates += 0"),
    ("late-threshold-sixty-seconds",
     "LATE_THRESHOLD_SEC = 86400",
     "LATE_THRESHOLD_SEC = 60"),
    ("sku-enters-labels",
     'LOW_CARDINALITY_LABELS = ("kind", "warehouse", "carrier", "supplier")',
     'LOW_CARDINALITY_LABELS = ("kind", "warehouse", "carrier", "supplier", "sku")'),
    ("minute-bucket-becomes-hour",
     "minute = corrected_time(event) // 60",
     "minute = corrected_time(event) // 3600"),
    ("dwell-can-go-negative",
     'node["dwell_sec"] = max(0, gap)',
     'node["dwell_sec"] = gap'),
    ("dwell-off-by-one",
     "gap = nodes[position + 1][\"corrected_at\"] - node[\"corrected_at\"]",
     "gap = nodes[position + 1][\"corrected_at\"] - node[\"corrected_at\"] + 1"),
    ("complete-means-picked",
     '"complete": "delivered" in present',
     '"complete": "carrier_pickup" in present'),
    ("missing-kinds-inverted",
     '"missing_kinds": [kind for kind in KINDS if kind not in present]',
     '"missing_kinds": [kind for kind in KINDS if kind in present]'),
    ("picked-equal-reserved-violates",
     'if row["picked"] > row["reserved"]:',
     'if row["picked"] >= row["reserved"]:'),
    ("delivered-check-inverted",
     'if row["delivered"] > row["picked"]:',
     'if row["delivered"] < row["picked"]:'),
    ("reserved-check-inverted",
     'if row["reserved"] > row["received"]:',
     'if row["reserved"] < row["received"]:'),
    ("burn-budget-is-target",
     "budget = 1.0 - target",
     "budget = target"),
    ("budget-never-exhausted",
     '"budget_exhausted": burn_rate >= 1.0',
     '"budget_exhausted": burn_rate > 100.0'),
    ("bad-orders-inverted",
     'bad = sum(1 for order in orders if not order.get("on_time"))',
     'bad = sum(1 for order in orders if order.get("on_time"))'),
    ("target-validation-removed",
     "if not 0 < target < 1:",
     "if False:"),
    ("v2-ticket-threshold-raised",
     '"v2": {"page_burn": 3.0, "ticket_burn": 1.5}',
     '"v2": {"page_burn": 3.0, "ticket_burn": 9.9}'),
    ("v2-page-threshold-raised",
     '"v2": {"page_burn": 3.0, "ticket_burn": 1.5}',
     '"v2": {"page_burn": 99.0, "ticket_burn": 1.5}'),
    ("unknown-rule-accepted",
     "if rule_version not in RULE_VERSIONS:",
     "if False:"),
    ("severity-names-swapped",
     'severity = "page" if slo["burn_rate"] >= rules["page_burn"] else "ticket"',
     'severity = "ticket" if slo["burn_rate"] >= rules["page_burn"] else "page"'),
    ("due-boundary-exclusive",
     'on_time = bool(delivered) and (due is None or delivered[-1]["corrected_at"] <= due)',
     'on_time = bool(delivered) and (due is None or delivered[-1]["corrected_at"] < due)'),
    ("close-boundary-exclusive",
     'original = [e for e in accepted if int(e["arrived_at"]) <= int(closed_at)]',
     'original = [e for e in accepted if int(e["arrived_at"]) < int(closed_at)]'),
    ("revision-never-advances",
     "        current = 2",
     "        current = 1"),
    ("unvalidated-snapshot-accepted",
     "        if not validated:",
     "        if False:"),
    ("rollback-shares-state",
     "        return copy.deepcopy(self._snapshots[name])",
     "        return self._snapshots[name]"),
    ("failed-batch-overwrites",
     '    if intake["rejected"]:',
     "    if False:"),
    ("unknown-kind-accepted",
     '    if event["kind"] not in KIND_RANK:',
     "    if False:"),
    ("negative-qty-accepted",
     '    if int(event.get("qty") or 0) < 0:',
     "    if False:"),
    ("stripped-fields-unreported",
     'HIGH_CARDINALITY_FIELDS = ("sku", "store", "order_id", "event_id")',
     "HIGH_CARDINALITY_FIELDS = ()"),
    ("pickup-counted-as-delivered",
     '"carrier_pickup": "picked",',
     '"carrier_pickup": "delivered",'),
    ("process-duplicates-hidden",
     '"duplicates": intake["duplicates"],',
     '"duplicates": 0,'),
]


def reference_source(workdir):
    workspace = workdir / "workspace"
    shutil.copytree(ROOT / "workspace", workspace)
    apply_patch(str(ROOT / "solution" / "reference.patch"), str(workspace))
    return (workspace / "supply_observe" / "pipeline.py").read_text(encoding="utf-8")


def run_mutants():
    started = time.time()
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        workdir = pathlib.Path(tmp)
        source = reference_source(workdir)
        for name, old, new in MUTANTS:
            if old not in source:
                results.append({"mutant": name, "killed": False,
                                "note": "anchor not found in reference"})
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
            results.append({
                "mutant": name,
                "killed": run.returncode != 0,
                "suite_tail": tail[-1] if tail else "",
            })
    killed = sum(1 for row in results if row["killed"])
    return {
        "mutants": len(results),
        "killed": killed,
        "kill_rate": round(killed / len(results), 4) if results else 0,
        "duration_sec": round(time.time() - started, 2),
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "checks" / "mutation_report.json"))
    args = parser.parse_args()
    report = run_mutants()
    pathlib.Path(args.out).write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("mutation mutants=%d killed=%d kill_rate=%.4f duration_sec=%.2f"
          % (report["mutants"], report["killed"], report["kill_rate"],
             report["duration_sec"]))
    return 0 if report["mutants"] >= 24 and report["kill_rate"] >= 0.85 else 1


if __name__ == "__main__":
    raise SystemExit(main())
