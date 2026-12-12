"""Offline checks for repeated comparisons against both competitors."""

import copy
import contextlib
import io
import json
import sys
import unittest
from unittest.mock import patch

from bench import series


class RepeatedRuns(unittest.TestCase):
    def setUp(self):
        self.first = json.loads((series.RESULTS / "commands.json").read_bytes())
        self.second = copy.deepcopy(self.first)
        for study in (self.first, self.second):
            study["environment"]["runs"] = 7
            for row in study["results"].values():
                for name, tool in row["tools"].items():
                    tool["median"] = [2 if name == "oil" else 5, 1, 123]
                    tool["samples"] = [tool["median"].copy() for _ in range(7)]
        self.tools = self.second["results"]["count"]["tools"]
        self.tools["oil"]["samples"][0][0] = 9

    def test_report_keeps_slower_rounds(self):
        summary = series.summarize([self.first, self.second])
        self.assertEqual(summary["leads_both_every_run"], 11)
        self.assertEqual(summary["gaps"], [])
        for comparison in summary["comparisons"][:2]:
            last = comparison["batches"][1]
            self.assertEqual(last["saving_pct"], 60)
            self.assertEqual(last["paired"]["wins"], 6)
            self.assertEqual(last["paired"]["losses"], 1)

    def test_tie_or_loss_to_either_rival_fails(self):
        for rival in ("rg", "bgrep"):
            for delay in (1, 2):
                clone = copy.deepcopy(self.second)
                ref = clone["results"]["count"]["tools"][rival]
                ref["median"][0] = delay
                for sample in ref["samples"]:
                    sample[0] = delay
                summary = series.summarize([self.first, clone])
                self.assertEqual(summary["gaps"], ["count"])
                self.assertEqual(summary["leads_both_every_run"], 10)

    def test_do_not_count_an_identical_run_twice(self):
        with self.assertRaisesRegex(ValueError, "duplicate run"):
            series.summarize([self.first, self.second, copy.deepcopy(self.first)])
        with self.assertRaisesRegex(ValueError, "at least two"):
            series.summarize([self.first])

    def test_metrics_keep_ties_distinct_from_faster_wall_time(self):
        metrics = series.summarize([self.first, self.second])["metrics"]
        self.assertEqual(metrics["wall_ms"]["lower_than_both"], 11)
        for column in ("cpu_ms", "peak_rss_KiB"):
            result = metrics[column]
            self.assertEqual(result["lower_than_both"], 0)
            self.assertEqual(len(result["ties_or_losses"]), 2 * 2 * 11)
        self.assertEqual(metrics["executable_bytes"]["total"], 5)

    def test_shared_program_must_be_identical_across_workloads(self):
        for study in (self.first, self.second):
            study["results"]["count"]["tools"]["oil"]["executable_bytes"] += 1
        with self.assertRaisesRegex(ValueError, "across workloads"):
            series.summarize([self.first, self.second])

    def test_requested_metrics_are_independent(self):
        for options, status in [
            (["--require-wins"], 0),
            (["--require", "cpu_ms"], 1),
            (["--require", "wall_ms", "--require", "peak_rss_KiB"], 1),
        ]:
            with (
                self.subTest(options=options),
                patch.object(sys, "argv", ["series.py", *options, "a", "b"]),
                patch.object(series.Path, "read_bytes", side_effect=[
                    json.dumps(self.first).encode(), json.dumps(self.second).encode(),
                ]),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(series.main(), status)

    def test_changed_experiment_or_invalid_samples_fail(self):
        for key, replacement in [
            ("executable_sha256", "a" * 64), ("command", ["ogrep"]),
            ("samples", []), ("median", [1, 2, 3]),
        ]:
            clone = copy.deepcopy(self.second)
            clone["results"]["count"]["tools"]["oil"][key] = replacement
            with self.assertRaises(ValueError, msg=key):
                series.summarize([self.first, clone])
        self.second["results"]["count"]["sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "changed output"):
            series.summarize([self.first, self.second])
        self.second["environment"]["core"] += 1
        with self.assertRaisesRegex(ValueError, "changed environment"):
            series.summarize([self.first, self.second])

    def test_full_pure_suite(self):
        for run in (self.first, self.second):
            run["environment"]["suite"] = "freestanding"
        self.assertEqual(series.summarize([self.first, self.second])["suite"], "freestanding")
        del self.second["results"]["usage"]
        with self.assertRaisesRegex(ValueError, "missing tasks"):
            series.summarize([self.first, self.second])


if __name__ == "__main__":
    unittest.main()
