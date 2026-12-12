"""Validate saved map timing evidence without running a compiler."""

import json
import unittest
from statistics import median

from . import batch, run


class BatchStudy(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(batch.SAVED.read_bytes(), object_pairs_hook=batch.compare.unique_keys)

    def test_saved_pairs(self):
        rows = batch.analyze(self.data)
        self.assertEqual(len(rows), 2 * len(run.PROBES))
        for key, row in rows.items():
            before, after = (self.data["results"][key][s]["samples_ns"] for s in ("before", "after"))
            changes = sorted(100 * (a - b) / b for b, a in zip(before, after, strict=True))
            self.assertEqual(row["paired_median_pct"], median(changes))
            self.assertEqual(row["interval_95_pct"], [changes[22], changes[38]])
            self.assertEqual(row["wins"], sum(x < 0 for x in changes))
        mapped = [rows[f"mapped/{name}"] for name in run.PROBES]
        self.assertEqual(sum(r["wins"] for r in mapped), 297)
        self.assertTrue(all(r["interval_95_pct"][1] < 0 for r in mapped))
        self.assertEqual(rows["plain/records"]["status"], "inconclusive")

    def test_counts_and_sizes(self):
        for name in run.PROBES:
            mapped = self.data["writes"][f"mapped/{name}"]
            plain = self.data["writes"][f"plain/{name}"]
            table = self.data["maps"][name]
            self.assertEqual(mapped["before"]["syscw"] - mapped["after"]["syscw"], 4 * table["functions"] - 1)
            for side in ("before", "after"):
                self.assertEqual(plain[side]["syscw"], 1)
                self.assertEqual(plain[side]["wchar"], self.data["outputs"][name]["bytes"])
                self.assertEqual(mapped[side]["wchar"] - plain[side]["wchar"], table["bytes"])

    def test_reject_inconsistent_evidence(self):
        data = self.data
        first = data["results"]["mapped/oil"]["before"]
        for obj, key, replacement, problem in [
            (data, "failures", ["build failed"], "failed study"),
            (data["environment"], "affinity", [2, 18], "affinity"),
            (data["pair_order_first_side"][0], 0, "missing/after", "schedule"),
            (data["inputs"]["ojq"], "files", [], "inputs"),
            (data["compilers"]["before"], "revision", batch.REVISIONS["after"], "compilers"),
            (data["maps"]["records"], "sha256", "0" * 64, "maps"),
            (data["outputs"]["fanout"], "bytes", 0, "outputs"),
            (data["writes"]["mapped/oil"]["after"], "syscw", 1174, "write counts"),
            (data["writes"]["mapped/ojq"]["before"], "wchar", 0, "write counts"),
            (data["writes"]["plain/records"]["after"], "syscw", True, "write counts"),
            (first, "samples_ns", first["samples_ns"][1:], "61 durations"),
            (first["warmups_ns"], 0, False, "nanoseconds"),
            (data, "results", {}, "matrix"),
        ]:
            with self.subTest(field=key):
                original = obj[key]
                obj[key] = replacement
                try:
                    with self.assertRaisesRegex(ValueError, problem):
                        batch.analyze(data)
                finally:
                    obj[key] = original


if __name__ == "__main__":
    unittest.main()
