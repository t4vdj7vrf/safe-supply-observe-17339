"""Compliance scan for the v3 live infrastructure contract.

Read only by default. With --out-dir, writes compliance_report.json
into that directory instead of touching the package. Proves zero
orphan modules from the pipeline entrypoint, zero duplicate files,
zero spoiler comments in the starting source, real driver pins, and
the compose and image boundaries, without modifying anything.
"""

import argparse
import ast
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = ROOT / "workspace" / "supply_observe"


def module_graph():
    graph = {}
    for path in sorted(BASE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        deps = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level:
                if node.module:
                    deps.add(node.module.split(".")[0])
                else:
                    for alias in node.names:
                        deps.add(alias.name.split(".")[0])
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("supply_observe."):
                        deps.add(alias.name.split(".")[1])
        graph[path.stem] = deps
    return graph


def reachable(graph, start):
    seen = set()
    stack = [start]
    while stack:
        name = stack.pop()
        if name in seen or name not in graph:
            continue
        seen.add(name)
        stack.extend(graph[name])
    return seen


def duplicate_files():
    by_hash = {}
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        if ".git" in path.parts or "__pycache__" in path.parts:
            continue
        if path.name == "checksums.sha256":
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        by_hash.setdefault(digest, []).append(
            str(path.relative_to(ROOT))
        )
    return [paths for paths in by_hash.values() if len(paths) > 1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args()
    problems = []

    sources = sorted(BASE.glob("*.py"))
    src_bytes = sum(path.stat().st_size for path in sources)
    if len(sources) < 14:
        problems.append("starting modules %d below 14" % len(sources))
    if src_bytes < 55000:
        problems.append("starting source bytes %d below 55000" % src_bytes)

    lines = []
    for path in sources:
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            # Pure punctuation and docstring delimiters are structure,
            # not duplicated content, so they stay out of the rate.
            if stripped and any(char.isalnum() for char in stripped):
                lines.append(stripped)
    duplicate_rate = 1.0 - len(set(lines)) / len(lines) if lines else 0.0
    if duplicate_rate > 0.20:
        problems.append("duplicate line rate %.4f above 0.20" % duplicate_rate)

    graph = module_graph()
    reached = reachable(graph, "pipeline")
    modules = {path.stem for path in sources} - {"__init__"}
    orphans = sorted(modules - reached)
    if orphans:
        problems.append("orphan modules: %s" % ", ".join(orphans))

    duplicates = duplicate_files()
    if duplicates:
        problems.append("duplicate files: %s" % duplicates)

    spoiler_phrases = [
        "baseline behaviour", "baseline derivation", "starting gate",
        "gate is open", "deliberately shallow", "trusts arrival",
        "never dedupes", "coupled fault", "starting implementation",
        "starting contract check",
    ]
    fake_phrases = [
        "no database driver", "without a server", "driver is injected",
        "standard library alone", "standard library only",
        "no postgres driver", "injects a permissively",
    ]
    scan_files = list(sources) + [
        ROOT / "instruction.md", ROOT / "README.md", ROOT / "Dockerfile",
        ROOT / "docker-compose.yml", ROOT / "db" / "README.md",
        ROOT / "LICENSE_AND_PROVENANCE.md",
    ]
    for path in scan_files:
        text = path.read_text(encoding="utf-8").lower()
        for phrase in spoiler_phrases + fake_phrases:
            if phrase in text:
                problems.append("%s contains %r" % (path.name, phrase))

    # Sealed host evidence is allowed only when the trial log
    # carries real metered tokens and the model diff is present.
    # A fabricated trial script or zero token log stays forbidden.
    sealed_tokens = 0
    trial_log = ROOT / "checks/model_trial_log.jsonl"
    if trial_log.exists():
        for line in trial_log.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                entry = {}
            sealed_tokens += int(entry.get("input_tokens", 0) or 0)
            sealed_tokens += int(entry.get("output_tokens", 0) or 0)
    sealed_evidence = (
        sealed_tokens > 0
        and (ROOT / "checks/model_trial_diff.patch").exists()
    )
    for forbidden in ("checks/model_trial.py",
                      "db/migrations",
                      "workspace/supply_observe/schema.sql",
                      "requirements.txt"):
        if (ROOT / forbidden).exists():
            problems.append("forbidden path present: %s" % forbidden)
    if not sealed_evidence:
        for forbidden in ("checks/model_trial_log.jsonl",
                          "checks/model_trial_report.md",
                          "milestones/trace.jsonl"):
            if (ROOT / forbidden).exists():
                problems.append("forbidden path present: %s" % forbidden)

    lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    for pin in ("pg8000==1.31.2", "redis==5.2.1"):
        if pin not in lock:
            problems.append("requirements.lock missing %s" % pin)

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    for needle in ("pip install --no-cache-dir -r requirements.lock",
                   "PYTHONDONTWRITEBYTECODE=1", "PYTHONUNBUFFERED=1",
                   "COPY requirements.lock", "COPY workspace",
                   "COPY db/init", "COPY fixtures",
                   "COPY instruction.md"):
        if needle not in dockerfile:
            problems.append("Dockerfile missing %s" % needle)
    for forbidden in ("COPY tests", "COPY solution", "COPY checkpoints",
                      "COPY checks", "COPY milestones", "COPY audit",
                      "COPY verification", "COPY verifier"):
        if forbidden in dockerfile:
            problems.append("Dockerfile contains %s" % forbidden)

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for needle in ("postgres:16.4-alpine", "redis:7.2-alpine",
                   "pg_isready", "redis-cli", "driver: bridge",
                   "internal: true", "PGHOST: db", "REDIS_HOST: cache",
                   "API_BASE_URL: http://api:8080",
                   "REQUIRE_LIVE_INFRA", "service_healthy",
                   "supply_observe.http_service",
                   "./workspace/supply_observe:/workspace/supply_observe:ro"):
        if needle not in compose:
            problems.append("docker-compose.yml missing %s" % needle)
    if "network_mode" in compose:
        problems.append("docker-compose.yml sets network_mode")

    storage = (BASE / "storage_pg.py").read_text(encoding="utf-8")
    for needle in ("import pg8000.dbapi", "pg8000.dbapi.connect",
                   "finally:", "SELECT 1"):
        if needle not in storage:
            problems.append("storage_pg.py missing %s" % needle)
    cache = (BASE / "cache_redis.py").read_text(encoding="utf-8")
    for needle in ("import redis", "redis.Redis", "setex", "sadd",
                   "finally:"):
        if needle not in cache:
            problems.append("cache_redis.py missing %s" % needle)
    http = (BASE / "http_service.py").read_text(encoding="utf-8")
    for needle in ("ThreadingHTTPServer", "/health", "process_fn"):
        if needle not in http:
            problems.append("http_service.py missing %s" % needle)

    anti = (ROOT / "tests" / "test_anti_cheat.py").read_text(
        encoding="utf-8"
    )
    if "sys.stdlib_module_names" not in anti:
        problems.append("anti-cheat allowlist is not stdlib based")
    narrow = "\\b" + "requ" + "ests\\b"
    if narrow in anti:
        problems.append("anti-cheat carries a narrow banned word regex")

    for stage in ("m1", "m2", "m3", "m4"):
        script = ROOT / "checkpoints" / stage / "verify.sh"
        if not script.is_file():
            problems.append("missing checkpoints/%s/verify.sh" % stage)
            continue
        text = script.read_text(encoding="utf-8")
        if "PYTHONDONTWRITEBYTECODE=1" not in text:
            problems.append("%s verify.sh lacks bytecode guard" % stage)
        if "python3 -B" not in text:
            problems.append("%s verify.sh lacks python3 -B" % stage)
        if re.search(r"\|\s*(tail|head)\b", text):
            problems.append("%s verify.sh pipes into a truncator" % stage)

    report = {
        "src_files": len(sources),
        "src_bytes": src_bytes,
        "duplicate_line_rate": round(duplicate_rate, 4),
        "orphan_modules": orphans,
        "duplicate_files": duplicates,
        "problems": problems,
    }
    if args.out_dir:
        out = pathlib.Path(args.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "compliance_report.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    print(
        "compliance src_files=%d src_bytes=%d dup_rate=%.4f "
        "orphans=%d duplicate_files=%d problems=%d"
        % (len(sources), src_bytes, duplicate_rate, len(orphans),
           len(duplicates), len(problems))
    )
    for problem in problems:
        print("compliance FAIL %s" % problem)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
