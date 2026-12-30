"""Semantic mutation runner across the reference module set.

Each mutant is a small, meaning changing edit to one reference module:
a flipped comparison, a dropped dedupe key component, a widened label
set, a moved alert threshold, a leaked identifier. A mutant is killed
when the behaviour suite fails against it. The gate is at least 28
mutants with a kill rate of at least 0.95. Results land in
checks/mutation_report.json when run without arguments, or in the
path given by --out.
"""

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "checks"))
from apply_patch import apply_patch  # noqa: E402

MUTANTS = [('clock-correction-sign',
  'trace_propagator.py',
  'return int(event["occurred_at"]) - int(event.get("clock_offset_sec") or 0)',
  'return int(event["occurred_at"]) + int(event.get("clock_offset_sec") or 0)'),
 ('causal-order-becomes-arrival',
  'trace_propagator.py',
  '    return (\n'
  '        int(event["causal_seq"]),\n'
  '        corrected_time(event),\n'
  '        KIND_RANK[event["kind"]],\n'
  '        str(event["event_id"]),\n'
  '    )',
  '    return (int(event["arrived_at"]), str(event["event_id"]))'),
 ('ingest-sort-becomes-arrival',
  'pipeline.py',
  'accepted.sort(key=ingest_key)',
  'accepted.sort(key=lambda e: int(e["arrived_at"]))'),
 ('dedupe-key-drops-source',
  'pipeline.py',
  'key = idempotency_key(event)',
  'key = (event["event_id"],)'),
 ('duplicate-count-frozen', 'pipeline.py', 'duplicates += 1', 'duplicates += 0'),
 ('late-threshold-sixty-seconds',
  'span_collector.py',
  'node["arrived_at"] - node["corrected_at"] > LATE_THRESHOLD_SEC',
  'node["arrived_at"] - node["corrected_at"] > 60'),
 ('sku-enters-labels',
  'pii_redactor.py',
  'LOW_CARDINALITY_LABELS = ("kind", "warehouse", "carrier", "supplier")',
  'LOW_CARDINALITY_LABELS = ("kind", "warehouse", "carrier", "supplier", "sku")'),
 ('redaction-leaks-identifiers', 'pii_redactor.py', 'if name not in IDENTIFIER_FIELDS', 'if True'),
 ('minute-bucket-becomes-hour',
  'metrics_registry.py',
  'minute = corrected_time(event) // 60',
  'minute = corrected_time(event) // 3600'),
 ('dwell-can-go-negative',
  'span_collector.py',
  'node["dwell_sec"] = max(0, gap)',
  'node["dwell_sec"] = gap'),
 ('dwell-off-by-one',
  'span_collector.py',
  'gap = nodes[position + 1]["corrected_at"] - node["corrected_at"]',
  'gap = nodes[position + 1]["corrected_at"] - node["corrected_at"] + 1'),
 ('complete-means-picked',
  'span_collector.py',
  '"complete": "delivered" in present',
  '"complete": "carrier_pickup" in present'),
 ('missing-kinds-inverted',
  'span_collector.py',
  '"missing_kinds": [kind for kind in KINDS if kind not in present]',
  '"missing_kinds": [kind for kind in KINDS if kind in present]'),
 ('picked-equal-reserved-violates',
  'inventory_ledger.py',
  'if row["picked"] > row["reserved"]:',
  'if row["picked"] >= row["reserved"]:'),
 ('delivered-check-inverted',
  'inventory_ledger.py',
  'if row["delivered"] > row["picked"]:',
  'if row["delivered"] < row["picked"]:'),
 ('reserved-check-inverted',
  'inventory_ledger.py',
  'if row["reserved"] > row["received"]:',
  'if row["reserved"] < row["received"]:'),
 ('burn-budget-is-target', 'slo_evaluator.py', 'budget = 1.0 - target', 'budget = target'),
 ('budget-never-exhausted',
  'slo_evaluator.py',
  '"budget_exhausted": burn_rate >= 1.0',
  '"budget_exhausted": burn_rate > 100.0'),
 ('bad-orders-inverted',
  'slo_evaluator.py',
  'bad = sum(1 for order in orders if not order.get("on_time"))',
  'bad = sum(1 for order in orders if order.get("on_time"))'),
 ('target-validation-removed', 'slo_evaluator.py', 'if not 0 < target < 1:', 'if False:'),
 ('v2-ticket-threshold-raised',
  'slo_evaluator.py',
  '"v2": {"page_burn": 3.0, "ticket_burn": 1.5}',
  '"v2": {"page_burn": 3.0, "ticket_burn": 9.9}'),
 ('v2-page-threshold-raised',
  'slo_evaluator.py',
  '"v2": {"page_burn": 3.0, "ticket_burn": 1.5}',
  '"v2": {"page_burn": 99.0, "ticket_burn": 1.5}'),
 ('unknown-rule-accepted',
  'slo_evaluator.py',
  'if rule_version not in RULE_VERSIONS:',
  'if False:'),
 ('severity-names-swapped',
  'alert_router.py',
  'severity = "page" if slo["burn_rate"] >= rules["page_burn"] else "ticket"',
  'severity = "ticket" if slo["burn_rate"] >= rules["page_burn"] else "page"'),
 ('alert-below-ticket-emitted',
  'alert_router.py',
  'if slo["burn_rate"] >= rules["ticket_burn"]:',
  'if slo["burn_rate"] >= 0:'),
 ('due-boundary-exclusive',
  'alert_router.py',
  'on_time = bool(delivered) and (due is None or delivered[-1]["corrected_at"] <= due)',
  'on_time = bool(delivered) and (due is None or delivered[-1]["corrected_at"] < due)'),
 ('close-boundary-exclusive',
  'timeline_revisions.py',
  'original = [e for e in mine if int(e["arrived_at"]) <= int(closed_at)]',
  'original = [e for e in mine if int(e["arrived_at"]) < int(closed_at)]'),
 ('revision-never-advances', 'timeline_revisions.py', '        current = 2', '        current = 1'),
 ('unvalidated-snapshot-accepted',
  'storage_pg.py',
  '        if not validated:',
  '        if False:'),
 ('rollback-shares-state',
  'storage_pg.py',
  '        return copy.deepcopy(self._snapshots[name])',
  '        return self._snapshots[name]'),
 ('failed-batch-overwrites', 'pipeline.py', '    if intake["rejected"]:', '    if False:'),
 ('unknown-kind-accepted',
  'supply_models.py',
  '    if event["kind"] not in KIND_RANK:',
  '    if False:'),
 ('negative-qty-accepted',
  'supply_models.py',
  '    if int(event.get("qty") or 0) < 0:',
  '    if False:'),
 ('stripped-fields-unreported',
  'pii_redactor.py',
  'HIGH_CARDINALITY_FIELDS = ("sku", "store", "order_id", "event_id")',
  'HIGH_CARDINALITY_FIELDS = ()'),
 ('pickup-counted-as-delivered',
  'supply_models.py',
  '"carrier_pickup": "picked",',
  '"carrier_pickup": "delivered",'),
 ('process-duplicates-hidden',
  'pipeline.py',
  '"duplicates": intake["duplicates"],',
  '"duplicates": 0,')]


def reference_sources(workdir):
    workspace = workdir / "workspace"
    shutil.copytree(ROOT / "workspace", workspace)
    apply_patch(str(ROOT / "solution" / "reference.patch"), str(workspace))
    base = workspace / "supply_observe"
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(base.glob("*.py"))
    }


def run_mutants():
    started = time.time()
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        workdir = pathlib.Path(tmp)
        sources = reference_sources(workdir)
        for name, filename, old, new in MUTANTS:
            source = sources.get(filename, "")
            if old not in source:
                results.append({"mutant": name, "file": filename,
                                "killed": False,
                                "note": "anchor not found in reference"})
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
            results.append({
                "mutant": name,
                "file": filename,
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
    parser.add_argument("--out", default=None)
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args()
    report = run_mutants()
    out_path = None
    if args.out_dir:
        out_dir = pathlib.Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "mutation_report.json"
    elif args.out:
        out_path = pathlib.Path(args.out)
    if out_path is not None:
        out_path.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
    print("mutation mutants=%d killed=%d kill_rate=%.4f duration_sec=%.2f"
          % (report["mutants"], report["killed"], report["kill_rate"],
             report["duration_sec"]))
    return 0 if report["mutants"] >= 30 and report["kill_rate"] >= 0.95 else 1


if __name__ == "__main__":
    raise SystemExit(main())
