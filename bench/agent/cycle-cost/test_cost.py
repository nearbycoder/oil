"""Check the saved measurements without executing a compiler."""

import json
import unittest
from copy import deepcopy
from statistics import median

from . import check, run


class Study(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(check.SAVED.read_bytes(), object_pairs_hook=check.compare.unique_keys)
        cls.results = check.analyze(cls.report)

    def test_pairs_and_table(self):
        for suite, size in (("build", 34), ("history", 6), ("walk", 7)):
            rounds = self.report["rounds_ns"][suite]
            self.assertEqual(len(rounds), 203)
            self.assertEqual(len(self.results[suite]), size)
            for job, result in self.results[suite].items():
                changes, differences = [], []
                for row in rounds[2:]:
                    (entry, a, b), = [pair for pair in row if pair[0].rsplit("/", 1)[0] == job]
                    x, y = (a, b) if entry.endswith("/before") else (b, a)
                    changes.append(100 * (y - x) / x)
                    differences.append((y - x) / 1e6)
                for unit, values in (("pct", changes), ("ms", differences)):
                    values.sort()
                    self.assertEqual(result[f"paired_median_{unit}"], median(values))
                    self.assertEqual(result[f"interval_95_{unit}"], [values[86], values[114]])
                self.assertEqual(result["wins"], sum(v < 0 for v in differences))
                self.assertEqual(result["status"] == "regression", sorted(changes)[86] > 5)
        text = "\n".join(check.markdown(self.results)).rstrip() + "\n"
        self.assertEqual(text, check.SAVED.with_name("results.md").read_text())

    def test_reject_corruption(self):
        for field, value in (("affinity", [6]), ("core", 6)):
            data = deepcopy(self.report)
            data["environment"][field] = value
            with self.assertRaises(ValueError):
                check.analyze(data)
        data = deepcopy(self.report)
        data["preflight"]["stages"][run.HOST]["bytes"] += 1
        with self.assertRaises(ValueError):
            check.analyze(data)
        jobs = run.matrices(self.report["inputs"])["build"]
        for index, value in ((0, "wrong/after"), (1, 0), (2, True)):
            rounds = deepcopy(self.report["rounds_ns"]["build"])
            rounds[0][0][index] = value
            with self.assertRaises(ValueError):
                check.analyze_suite(rounds, jobs, run.SEEDS["build"])
