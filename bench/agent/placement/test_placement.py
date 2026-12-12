"""Exercise the placement report without invoking either seed or perf."""

import unittest

from . import check, run


class PlacementTests(unittest.TestCase):
    def setUp(self):
        self.data = check.load(run.HERE / "raw")

    def test_reports(self):
        for name, (table, sha) in check.SAVED.items():
            with self.subTest(name=name):
                data = check.load(run.HERE / name, sha)
                self.assertEqual(check.markdown(data), (run.HERE / table).read_text())

    def test_selection(self):
        chosen, _, ranks = check.validate(self.data)
        self.assertEqual(chosen[-1], ("bs-065", "cs-298"))
        self.assertEqual(set(ranks[::2]).intersection({"inst-010", "inst-026"}), {"inst-026"})
        for row in self.data["cs-measure"]["cs-000"]:
            row[2] = 10**9
        with self.assertRaises(ValueError):
            check.validate(self.data)

    def test_order(self):
        row = next(iter(self.data["crossoverreload"].values()))[0]
        row[2] = "after" if row[2] == "before" else "before"
        with self.assertRaisesRegex(ValueError, "pair order"):
            check.validate(self.data)

    def test_incomplete_controls(self):
        self.data["cb"]["inst-002"].pop()
        with self.assertRaisesRegex(ValueError, "sample count"):
            check.validate(self.data)

    def test_invalid_counter_or_duration(self):
        self.data["ca"]["inst-015"][0][0] = True
        with self.assertRaisesRegex(ValueError, "counter vector"):
            check.validate(self.data)
        data = check.load(run.HERE / "repeat")
        next(iter(data["retested"].values()))[0][1] = 0
        with self.assertRaisesRegex(ValueError, "positive integer"):
            check.validate(data)


if __name__ == "__main__":
    unittest.main()
