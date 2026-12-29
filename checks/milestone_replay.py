"""Replay the M1 to M4 milestone records.

Checks that the dependency graph is acyclic, every checkpoint entry
points at an existing directory holding a checkpoint.json record that
names its milestone, the trace carries one timed line per
milestone with wait and token fields, and checkpoint hashes still
match the files they froze.
"""

import argparse
import hashlib
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out",
                        default=str(ROOT / "checks" / "milestones_report.json"))
    args = parser.parse_args()
    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text(encoding="utf-8"))
    nodes = [node["id"] for node in dag["milestones"]]
    edges = [(edge["from"], edge["to"]) for edge in dag["edges"]]
    # Kahn topological walk; anything left over means a cycle.
    remaining = set(nodes)
    progressed = True
    order = []
    while remaining and progressed:
        progressed = False
        for node in sorted(remaining):
            blockers = [src for src, dst in edges if dst == node and src in remaining]
            if not blockers:
                order.append(node)
                remaining.discard(node)
                progressed = True
    acyclic = not remaining

    checkpoints = {}
    hashes_ok = True
    for node in dag["milestones"]:
        # The DAG checkpoint field names a directory; the record lives
        # in checkpoint.json inside it. A file path here is a defect.
        directory = ROOT / node["checkpoint"]
        record_path = directory / "checkpoint.json"
        if not directory.is_dir() or not record_path.is_file():
            checkpoints[node["id"]] = "missing"
            hashes_ok = False
            continue
        record = json.loads(record_path.read_text(encoding="utf-8"))
        if record.get("milestone_id") != node["id"]:
            hashes_ok = False
        checkpoints[node["id"]] = record["status"]
        for rel, expected in record.get("frozen_hashes", {}).items():
            if sha256_of(ROOT / rel) != expected:
                hashes_ok = False

    trace_rows = [
        json.loads(line)
        for line in (ROOT / "milestones" / "trace.jsonl").read_text(
            encoding="utf-8").splitlines()
        if line.strip()
    ]
    trace_ok = (
        sorted(row["milestone_id"] for row in trace_rows) == sorted(nodes)
        and all("timestamp" in row and "wait_ms" in row
                and "input_tokens" in row and "output_tokens" in row
                for row in trace_rows)
    )
    report = {
        "milestones": nodes,
        "topological_order": order,
        "acyclic": acyclic,
        "checkpoints": checkpoints,
        "frozen_hashes_match": hashes_ok,
        "trace_lines": len(trace_rows),
        "trace_fields_ok": trace_ok,
        "planned_hours": sum(node["planned_hours"] for node in dag["milestones"]),
    }
    pathlib.Path(args.out).write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("milestones order=%s acyclic=%s hashes=%s trace=%d planned_hours=%d"
          % (",".join(order), acyclic, hashes_ok, len(trace_rows),
             report["planned_hours"]))
    ok = acyclic and hashes_ok and trace_ok and all(
        status == "passed" for status in checkpoints.values())
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
