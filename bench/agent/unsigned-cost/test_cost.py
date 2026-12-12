"""Regenerate the table and independently verify all 201-pair intervals."""

import json
import unittest
from copy import deepcopy

from . import check


class Study(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(check.SAVED.read_bytes(), object_pairs_hook=check.compare.unique_keys)
        cls.rows = check.analyze(cls.report)

    def test_table(self):
        self.assertEqual(check.markdown(self.rows) + "\n", check.SAVED.with_name("results.md").read_text())
        self.assertEqual(len(self.rows), 38)
        self.assertEqual(sum(r["wins"] for r in self.rows.values()), 7239)
        self.assertEqual(sum(r["losses"] for r in self.rows.values()), 399)

    def test_intervals(self):
        for name, row in self.rows.items():
            with self.subTest(job=name):
                samples = self.report["results"][name]
                old, new = (samples[side]["samples_ns"] for side in ("before", "after"))
                delta = [a - b for b, a in zip(old, new, strict=True)]
                pct = [100 * d / b for d, b in zip(delta, old, strict=True)]
                for unit, values in (("pct", pct), ("ms", [d / 1e6 for d in delta])):
                    ordered = sorted(values)
                    self.assertEqual(len(ordered), 201)
                    self.assertEqual(row["paired_median_" + unit], ordered[100])
                    self.assertEqual(row["interval_95_" + unit], [ordered[86], ordered[114]])
                self.assertLess(max(row["first"].values()), 0)
                self.assertLess(sorted(pct)[114], 0)

    def test_reject_changed_evidence(self):
        for path, value in [
            (("environment", "affinity"), [7, 23]),
            (("after", "linux-x64", "sha256"), "0" * 64),
            (("outputs", "guards/linux-arm64", "bytes"), 0),
            (("pair_order_first_side", 3, 0), "unknown/before"),
            (("results", "deep_chain-forward/linux-x64", "before", "samples_ns", 3), 0),
            (("results", "oil/linux-x64", "after", "warmups_ns"), []),
        ]:
            with self.subTest(path=path):
                report = deepcopy(self.report)
                target = report
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                with self.assertRaises(ValueError):
                    check.analyze(report)
