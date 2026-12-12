"""Cross-check the checked-in table directly against the ordered pairs."""
import json
import unittest
from copy import deepcopy

from . import check, run


class Study(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(check.SAVED.read_bytes(), object_pairs_hook=check.compare.unique_keys)
        cls.rows = check.analyze(cls.report)
        cls.fixed = json.loads(check.SAVED.with_name("fixed.json").read_bytes(),
                               object_pairs_hook=check.compare.unique_keys)
        cls.initial = check.analyze(cls.fixed)
        cls.repeat = json.loads(check.SAVED.with_name("repeat.json").read_bytes(),
                                object_pairs_hook=check.compare.unique_keys)
        cls.repeated = check.analyze(cls.repeat)

    def test_table(self):
        self.assertEqual(check.markdown(self.rows) + "\n", check.SAVED.with_name("results.md").read_text())
        self.assertEqual(check.markdown(self.initial) + "\n", check.SAVED.with_name("fixed.md").read_text())
        self.assertEqual(check.markdown(self.repeated) + "\n", check.SAVED.with_name("repeat.md").read_text())
        self.assertEqual(set(self.initial), {rev[:8] for rev in run.BASELINES})
        self.assertEqual(set(self.rows), set(self.initial) | {"control"})
        for jobs in (*self.rows.values(), *self.initial.values(), *self.repeated.values()):
            self.assertEqual(len(jobs), 40)

    def test_ranks_and_wins(self):
        self.check_pairs(self.report, self.rows)
        self.check_pairs(self.fixed, self.initial)
        self.check_pairs(self.repeat, self.repeated)

    def check_pairs(self, report, rows):
        for key, pair in report["results"].items():
            with self.subTest(job=key):
                label, job = key.split("/", 1)
                row = rows[label][job]
                before, after = (pair[s]["samples_ns"] for s in ("before", "after"))
                delta = [a - b for b, a in zip(before, after, strict=True)]
                self.assertEqual(row["wins"], sum(d < 0 for d in delta))
                self.assertEqual(row["ties"], delta.count(0))
                self.assertEqual(row["losses"], sum(d > 0 for d in delta))
                pct = [100 * d / b for d, b in zip(delta, before, strict=True)]
                for unit, values in (("pct", pct), ("ms", [d / 1e6 for d in delta])):
                    ordered = sorted(values)
                    size, low, high = (61, 22, 38) if report is self.repeat else (201, 86, 114)
                    self.assertEqual(len(ordered), size)
                    self.assertEqual(row["paired_median_" + unit], ordered[size // 2])
                    self.assertEqual(row["interval_95_" + unit], [ordered[low], ordered[high]])

    def test_refuse_modified_evidence(self):
        for path, value in [
            (("environment", "affinity"), [11, 27]),
            (("stages", "linux-arm64", "sha256"), "0" * 64),
            (("outputs", "checked/linux-x64", "bytes"), 0),
            (("pair_order_first_side", 3, 0), "unknown/before"),
            (("copy_order", 20, 1), "missing"),
            (("control",), run.SOURCE),
            (("results", "1e15b7d9/records/linux-x64", "after", "samples_ns", 4), 0),
            (("results", "1462112e/updates/linux-arm64", "before", "warmups_ns"), []),
        ]:
            with self.subTest(path=path):
                report = deepcopy(self.report)
                target = report
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                report["content_sha256"] = run.recovery.digest(report)
                with self.assertRaises(ValueError):
                    check.analyze(report)
