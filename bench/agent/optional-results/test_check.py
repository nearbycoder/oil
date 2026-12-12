"""Guard the sample pairing, warmup exclusion and replay metadata."""
import json
import unittest

from . import cases, check


def load():
    return json.loads((cases.HERE / "base.json").read_bytes())


class Archive(unittest.TestCase):
    def test_direction_and_warmups(self):
        report = load()
        for i, jobs in enumerate(report["rounds"]):
            for item in jobs:
                r, d = (100, 90) if i not in (0, 1, 66, 67) else (100, 150)
                item[2:] = [r, d] if item[1] == "RD" else [d, r]
        rows = check.analyze(report, "base")
        self.assertEqual([r["pairs"] for _, r, *_ in rows], [64] * 3 + [32] * 3)
        for _, row, rd, dr in rows:
            self.assertEqual((row["wins"], row["paired_median_pct"], rd, dr),
                             (row["pairs"], -10, -10, -10))

    def test_reject_changes(self):
        for path, value in [
            (("host", "core"), 13), (("start", "affinity"), [14, 30]),
            (("fixtures", "gauge/zero", "stdout", "bytes"), 0),
            (("manifest", "linux-arm64", "alerts", "R", "rejected_at", "retry"), 0),
            (("manifest", "linux-x64", "gauge", "D", "functions", "main"), 0),
            (("rounds", 0, 0, 2), 0), (("rounds", 5, 1, 3), True),
            (("rounds", 8, 1, 1), "RR"), (("rounds", 2, 1, 2), 10**15),
            (("rounds", -1), []),
        ]:
            with self.subTest(path=path):
                report = load()
                obj = report
                for key in path[:-1]:
                    obj = obj[key]
                obj[path[-1]] = value
                with self.assertRaises(ValueError):
                    check.analyze(report, "base")
