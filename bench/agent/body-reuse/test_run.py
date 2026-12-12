"""Check response matching and recompute the saved run without executing Oil."""

import json
import unittest
from statistics import median

from . import run


class ReuseStudy(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(run.SAVED.read_bytes(), object_pairs_hook=run.compare.unique_keys)

    def test_reuse_counts(self):
        for name, (repeat, edit) in {
            "smoke": (2, 1), "distance": (12, 11), "opaste": (28, 27), "packet": (0, 0)
        }.items():
            frames = self.report["inputs"]["frames"][name]
            self.assertEqual([frames[p]["skipped"] for p in run.PHASES], [0, repeat, edit, 0, None, 0])
            self.assertEqual(frames["cold"]["sha256"], frames["repeat"]["sha256"])
            self.assertNotEqual(frames["repeat"]["sha256"], frames["edit"]["sha256"])
            self.assertEqual(frames["cold"]["bytes"], frames["edit"]["bytes"])
            self.assertEqual(frames["resize"]["bytes"], frames["edit"]["bytes"] + 1)
            self.assertEqual(frames["resize"], frames["repair"])

    def test_exact_bytes_even_on_error(self):
        seed = [line.encode() for line in self.report["fresh_json"]["opaste"]]
        frames = self.report["inputs"]["frames"]["opaste"]
        stats = [run.oracle("opaste", p, bytes(frames[p]["bytes"]), line)
                 for p, line in zip(run.PHASES, seed, strict=True)]
        self.assertEqual(stats[4], seed[4])
        self.assertEqual(stats[2], seed[2].replace(b'"reused":0', b'"reused":27'))
        for index, replacement in [(2, seed[2]), (4, seed[4].replace(b"edit.oil", b"other.oil")),
                                   (4, seed[4].replace(b"{", b"{ ", 1)), (5, stats[1])]:
            changed = stats.copy()
            changed[index] = replacement
            with self.assertRaises(ValueError):
                run.validate("opaste", "after", changed, stats)

    def test_paired_totals(self):
        rows = run.analyze(self.report)
        for name, results in self.report["samples_ns"].items():
            totals = {key: [sum(session) for session in sessions[2:]] for key, sessions in results.items()}
            for baseline in ("fresh", "before"):
                differences = sorted(100 * (a - b) / b for a, b in
                                     zip(totals["after"], totals[baseline], strict=True))
                summary = rows[name]["total"][baseline]
                self.assertEqual(summary["paired_median_pct"], median(differences))
                self.assertEqual(summary["interval_95_pct"], [differences[22], differences[38]])
        self.assertEqual(rows["distance"]["edit"]["before"]["wins"], 61)
        self.assertEqual(rows["opaste"]["edit"]["before"]["wins"], 61)
        self.assertEqual(rows["packet"]["total"]["before"]["status"], "inconclusive")
        self.assertGreater(rows["smoke"]["total"]["before"]["interval_95_pct"][0], 0)

    def test_reject_drift(self):
        data = self.report
        series = data["samples_ns"]["distance"]["before"]
        for obj, key, bad, reason in [
            (data["environment"], "affinity", [11, 27], "affinity"),
            (data["order"][0], 0, "unknown/fresh", "schedule"),
            (data["inputs"]["sha256"]["after"], run.COMPILER, "0" * 64, "inputs"),
            (data["inputs"]["frames"]["packet"]["repeat"], "skipped", 4, "reuse"),
            (data["binaries"], "fresh", "a" * 64, "compiler"),
            (data["samples_ns"]["distance"], "before", series[:-1], "rounds"),
            (series[0], 1, False, "nanoseconds"),
            (series[2], 3, -1, "nanoseconds"),
        ]:
            with self.subTest(key=key):
                original = obj[key]
                obj[key] = bad
                try:
                    with self.assertRaisesRegex(ValueError, reason):
                        run.analyze(data)
                finally:
                    obj[key] = original


if __name__ == "__main__":
    unittest.main()
