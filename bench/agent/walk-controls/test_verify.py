"""Exercise the saved report and fail closed on changes to its evidence."""

import copy
import json
import unittest

from . import run, verify


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((run.HERE / "raw.json").read_bytes())

    def test_offline(self):
        self.assertEqual(len(verify.verify(self.report)), 8)

    def test_reject_changes(self):
        for path, value in [
            (("protocol", "revisions", "before", "revision"), run.REVISIONS["after"]),
            (("protocol", "revisions", "after", "sources", "ofd", 0, 1), "0" * 64),
            (("protocol", "revisions", "after", "binaries", "odu", "sha256"), "0" * 64),
            (("protocol", "revisions", "before", "tasks", "find", "command", 8), "txt"),
            (("host", "affinity"), [6]),
            (("studies", 0, "fixture", "files"), 16383),
            (("studies", 0, "pre", "find", "after", "stdout_sha256"), "0" * 64),
            (("studies", 0, "post", "usage", "before", "stderr_bytes"), 1),
            (("studies", 1, "arm64", "allfiles", "before", "status"), 1),
            (("studies", 0, "rounds", 0, "pairs", 0, "before", 3), False),
            (("studies", 0, "rounds", 1, "loadavg"), [1, -1, 2]),
            (("studies", 0, "rounds", 2, "pairs", 0, "before", 0), 0),
            (("studies", 0, "rounds", 2, "pairs", 0, "after", 3), 1),
            (("studies", 0, "rounds", 3, "pairs", 0, "first"), "unknown"),
            (("studies", 0, "rounds", 4, "pairs"), []),
            (("studies", 1, "summary", "apparent", "wall", "interval_95_ms"), [0, 0]),
        ]:
            with self.subTest(path=path):
                report = copy.deepcopy(self.report)
                target = report
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                with self.assertRaises(ValueError):
                    verify.verify(report)


if __name__ == "__main__":
    unittest.main()
