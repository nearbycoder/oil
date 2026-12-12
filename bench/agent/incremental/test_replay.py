"""Negative controls for the local replay and its archived measurements."""

import json
import unittest
from unittest.mock import patch

from . import cases, report, run


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(report.LOCAL.read_bytes())
        self.rows = self.data["traces"]["stock"]["steps"]

    def reject(self, pattern):
        with self.assertRaisesRegex(ValueError, pattern):
            report.check(self.data)

    def test_recorded_pairs(self):
        report.check(self.data)

    def test_previous_runner_falsely_reused(self):
        before = self.rows["rewire"]["observation"]["cache"]["runner"]
        self.rows["new-leaf"]["observation"]["cache"]["runner"].update(before, hit=True)
        self.reject("new-leaf: stale runner key")

    def test_published_failed_check(self):
        self.rows["repeat-error"]["observation"]["cache"]["hit"] = True
        self.reject("repeat-error cache")

    def test_shifted_diagnostic(self):
        issue = self.rows["two-errors"]["observation"]["control"]["report"]["diagnostics"][1]
        issue["combinedByte"] += 1
        self.reject("two-errors control")

    def test_partial_suite_hides_changed_assertion(self):
        self.rows["assertion"]["observation"]["focused"] = self.rows["warm"]["observation"]["focused"]
        self.reject("assertion")

    def test_stale_graph_claims_fresh_lock(self):
        obs = self.rows["stale-graph"]["observation"]
        obs["lock_sha256"] = obs["snapshot_sha256"]
        self.reject("stale-graph")

    def test_rename_loses_guard_evidence(self):
        self.rows["rename"]["observation"]["control"]["report"]["baseline"]["missing"].clear()
        self.reject("rename control")

    def test_unselected_failure_must_reach_full_suite(self):
        full = self.rows["outside-selection"]["observation"]["control"]["report"]["suite"]
        full["tests"][1]["ok"] = True
        self.reject("outside-selection control")

    def test_missing_lock_measurement(self):
        self.rows["relock-graph"]["samples"][0][2] = None
        self.reject("invalid lock_ns")

    def test_missing_partner(self):
        self.rows["cold"]["samples"][0][4] = False
        self.reject("invalid cached_ns")

    def test_missing_round(self):
        self.rows["rename"]["samples"].pop()
        self.reject("rename")

    def test_wrong_order(self):
        self.rows["warm"]["samples"][0][0] = "unknown"
        self.reject("warm order")

    def test_pair_rejects_difference_outside_suite(self):
        fresh = self.rows["cold"]["observation"]["focused"]
        cached = dict(fresh, exit=2)
        with patch.object(run, "timed", return_value=(None, 1)), \
             patch.object(run, "decode", side_effect=[fresh, cached]):
            with self.assertRaisesRegex(ValueError, "cached vs fresh"):
                run.pair(report.LOCAL.parent, cases.Step("cold"), "cached")

    def test_paired_difference_precedes_median(self):
        medians, diff = report.measures([[None, None, f*10**6, c*10**6, None]
                                         for f, c in [(2, 6), (10, 7), (20, 23)]])
        self.assertEqual(medians[2:4], [10, 7])
        self.assertEqual((diff["wins"], diff["median_ms"], diff["interval_95_ms"]), (1, 3, None))
