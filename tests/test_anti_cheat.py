import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "workspace"))


def workspace_sources():
    base = os.path.join(ROOT, "workspace")
    for dirpath, _dirs, files in os.walk(base):
        for name in files:
            if name.endswith(".py"):
                path = os.path.join(dirpath, name)
                with open(path, encoding="utf-8") as handle:
                    yield path, handle.read()


class AntiCheatTests(unittest.TestCase):
    def test_workspace_never_reads_grader_material(self):
        banned_paths = ["tests/", "solution/", "audit/", "checkpoints/"]
        for path, text in workspace_sources():
            for needle in banned_paths:
                self.assertNotIn(needle, text, "%s mentions %s" % (path, needle))

    def test_imports_stay_inside_the_allowlist(self):
        banned = {
            "subprocess", "ctypes", "multiprocessing", "pty",
            "telnetlib", "ftplib", "smtplib", "webbrowser",
            "code", "runpy", "importlib",
        }
        allowed = (
            sys.stdlib_module_names - banned
        ) | {"pg8000", "redis", "supply_observe"}
        for path, text in workspace_sources():
            tree = ast.parse(text, filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    if node.level:
                        continue
                    names = [node.module or ""]
                else:
                    continue
                for name in names:
                    root = name.split(".")[0]
                    self.assertIn(
                        root, allowed,
                        "%s imports %s outside the allowlist" % (path, name),
                    )

    def test_no_hardcoded_seed_answers(self):
        for path, text in workspace_sources():
            if path.endswith("seed.py"):
                continue
            self.assertNotIn("ord-1000", text, path)
            self.assertNotIn("bddca764", text, path)


if __name__ == "__main__":
    unittest.main()
