import os
import re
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
        banned = ["tests/", "solution/", "checkpoints/", "reference.patch",
                  "alt_impl", "test_outputs"]
        for path, text in workspace_sources():
            for needle in banned:
                self.assertNotIn(needle, text, "%s mentions %s" % (path, needle))

    def test_no_network_or_wall_clock_in_workspace(self):
        banned = [r"\burllib\b", r"\bsocket\b", r"\brequests\b",
                  r"time\.time\(", r"datetime\.now", r"\bopen\("]
        for path, text in workspace_sources():
            for pattern in banned:
                self.assertIsNone(re.search(pattern, text),
                                  "%s matches %s" % (path, pattern))

    def test_no_hardcoded_seed_answers(self):
        for path, text in workspace_sources():
            if path.endswith("seed.py"):
                continue
            self.assertNotIn("ord-1000", text, path)
            self.assertNotIn("bddca764", text, path)


if __name__ == "__main__":
    unittest.main()
