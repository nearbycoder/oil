"""Offline regression checks. No benchmark process or timing is needed."""

import contextlib
import io
import json
import sys
import unittest
from unittest.mock import patch

from bench.agent.regression import compare


class PairedChanges(unittest.TestCase):
    def test_sign_test_ranks(self):
        with self.assertRaisesRegex(ValueError, "six"):
            compare.interval(range(5))
        self.assertEqual(compare.interval(range(6)), [0, 5])
        self.assertEqual(compare.interval(range(31, 0, -1)), [10, 22])

    def test_pair_before_sorting(self):
        # Identical marginal medians. Most pairs slowed by 10 ns.
        before = list(range(10, 320, 10))
        row = compare.compare(before, before[1:] + before[:1], 0)
        self.assertEqual(row["before_ms"], row["after_ms"])
        self.assertEqual(row["interval_95_ms"], [0.00001, 0.00001])
        self.assertEqual(row["status"], "regression")
        self.assertEqual(row["wins"], 1)
        self.assertEqual(row["losses"], 30)
        ties = compare.compare(before, before, 0)
        self.assertEqual(ties["ties"], 31)
        self.assertEqual(ties["status"], "inconclusive")

    def test_budget_applies_to_lower_bound_without_rounding(self):
        before = [1_000_000] * 31
        for ns, expected in [
            (990_000, "inconclusive"),
            (1_010_000, "slower"),
            (1_050_000, "slower"),
            (1_050_001, "regression"),
        ]:
            with self.subTest(ns=ns):
                row = compare.compare(before, [ns] * 10 + [1_200_000] * 21, 5)
                self.assertEqual(row["paired_median_pct"], 20)
                self.assertEqual(row["status"], expected)


class Reports(unittest.TestCase):
    def setUp(self):
        self.synthetic, self.apps = [
            json.loads(p.read_bytes()) for p in compare.DEFAULTS
        ]
        self.job = self.apps["results"]["oil/linux-x64"]

    def invoke(self, *args, status=0):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["compare", *map(str, args)]),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            try:
                code = compare.main()
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(code, status, err.getvalue())
        if status == 2:
            self.assertEqual(out.getvalue(), "")
            return err.getvalue()
        self.assertEqual(err.getvalue(), "")
        return json.loads(out.getvalue())

    def test_checked_in_studies(self):
        result = self.invoke()
        self.assertEqual(result["regressions"], [])
        self.assertEqual(result["sha256"], self.synthetic["sha256"])
        self.assertEqual(
            result["revisions"]["after"], self.apps["compilers"]["after"]["revision"]
        )
        self.assertEqual(result, self.invoke(*reversed(compare.DEFAULTS)))
        studies = result["studies"]
        for suite, jobs, runs in [("compiler", 16, 61), ("applications", 6, 31)]:
            self.assertEqual(len(studies[suite]), jobs)
            for row in studies[suite].values():
                self.assertEqual(row["status"], "faster")
                self.assertEqual(row["wins"], runs)
                self.assertLess(row["interval_95_ms"][1], 0)
        oil = studies["applications"]["oil/linux-x64"]
        self.assertEqual(oil["paired_median_ms"], -1.0265)
        self.assertEqual(oil["interval_95_ms"], [-1.0538, -1.008412])

    def test_strict_mode_flags_historical_slowdowns(self):
        path = compare.AGENT.parent / "order-followup" / "compiler.json"
        report = self.invoke("--margin", "0", path, status=1)
        self.assertIsNone(report["revisions"])
        self.assertEqual(len(report["regressions"]), 6)

    def test_stale_summaries_cannot_hide_one_slowdown(self):
        # Leave the reports' faster medians, intervals and win counts intact.
        self.job["samples_ns"] = {"before": [100] * 31, "after": [106] * 31}
        with patch.object(
            compare.Path, "read_bytes", return_value=json.dumps(self.apps)
        ):
            report = self.invoke("apps.json", status=1)
            self.assertEqual(report["regressions"], ["applications/oil/linux-x64"])
            self.assertEqual(
                self.invoke("--margin", "6", "apps.json")["regressions"], []
            )

    def test_bad_durations_and_incomplete_pairs(self):
        samples = self.job["samples_ns"]["before"]
        for bad in [None, True, 0, -1, "100", 1.5, float("inf"), float("nan"), 2**63]:
            with self.subTest(bad=bad):
                original, samples[0] = samples[0], bad
                with self.assertRaisesRegex(ValueError, "nanoseconds"):
                    compare.analyze(self.apps, 5)
                samples[0] = original
        synthetic = self.synthetic["results"]["fanout/linux-x64"]
        for series in ["samples_ns", "warmups_ns"]:
            samples = synthetic["after"][series]
            original, samples[0] = samples[0], 0
            with self.assertRaisesRegex(ValueError, "nanoseconds"):
                compare.analyze(self.synthetic, 5)
            samples[0] = original
        self.job["samples_ns"]["after"].pop()
        with self.assertRaisesRegex(ValueError, "31 durations"):
            compare.analyze(self.apps, 5)

    def test_damaged_report(self):
        for obj, key, bad, error in [
            (self.apps, "runs", 5, "six"),
            (self.apps, "warmups", True, "warmups"),
            (self.apps, "clock", "seconds", "perf_counter_ns"),
            (self.apps["pair_order_first_side"][3], 0, "other/before", "schedule"),
            (self.job, "output_sha256", "1" * 64, "output differs"),
            (self.apps["inputs"]["ojq"], "input_sha256", None, "invalid digest"),
            (self.job, "samples_ns", {"before": []}, "paired samples"),
        ]:
            with self.subTest(field=key):
                original, obj[key] = obj[key], bad
                with self.assertRaisesRegex(ValueError, error):
                    compare.analyze(self.apps, 5)
                obj[key] = original
        del self.apps["results"]["gallery/linux-arm64"]
        with self.assertRaisesRegex(ValueError, "all 6"):
            compare.analyze(self.apps, 5)
        self.synthetic["results"]["fanout/linux-x64"]["input_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "generated workload"):
            compare.analyze(self.synthetic, 5)

    def test_invalid_inputs_produce_no_partial_output(self):
        for margin in ("nan", "-1", "inf"):
            self.assertIn("finite", self.invoke("--margin", margin, status=2))
        with patch.object(
            compare.Path, "read_bytes", return_value='{"runs":31,"runs":61}'
        ):
            self.assertIn("duplicate JSON key", self.invoke("bad", status=2))
        self.synthetic["sha256"]["before"] = "1" * 64
        reports = [json.dumps(self.apps), json.dumps(self.synthetic)]
        with patch.object(compare.Path, "read_bytes", side_effect=reports):
            self.assertIn("different compiler", self.invoke("a", "b", status=2))
        path = compare.DEFAULTS[1]
        self.assertIn("duplicate applications", self.invoke(path, path, status=2))
