"""Offline controls for the change runner and the d853660 evidence."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import risk
from .cases import EXACT, REMAINING, SHORT
from .oracle import ROOT, sha, snapshots


class RiskTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(risk.SAVED.read_bytes())
        self.traces = self.data["traces"]

    def row(self, trace, step):
        return next(row for row in self.traces[trace] if row["step"] == step)

    def test_evidence_matches_inputs_and_expectations(self):
        self.assertEqual(self.data["inputs"]["revision"], risk.PIN)
        for path, digest in self.data["inputs"]["runner"].items():
            self.assertEqual(sha((ROOT / path).read_bytes()), digest, path)
        self.assertEqual(list(self.traces), list(risk.TRACES))
        for name, make in risk.TRACES.items():
            for row, (step, files, lock, _) in zip(self.traces[name], snapshots(make()), strict=True):
                with self.subTest(trace=name, step=step.name):
                    self.assertEqual(row["step"], step.name)
                    self.assertEqual(row["lock"], sha(lock))
                    self.assertEqual(row["stdout"], step.output)
                    self.assertEqual(row["diagnostic"], risk.diagnostic(step, files) if step.error else None)
                    if step.stage == "test":
                        self.assertEqual(row["full"]["failed"], list(step.failed))
                        self.assertIs(row["cache"]["runner"], bool(step.reuse))
                    else:
                        self.assertIsNone(row["cache"]["runner"])
                    for key, value in risk.score(row).items():
                        self.assertEqual(row[key], value)
        self.assertEqual(risk.summarize(self.traces), self.data["summary"])

    def test_disabled_guard_would_miss_rename(self):
        row = self.row("private", "rename")
        self.assertEqual(row["full"]["missing"], [REMAINING])
        self.assertEqual(row["selections"]["fixed"], ["unknown " + REMAINING])
        self.assertEqual(risk.score(row)["wrong"], ["check", "delta", "carry"])
        self.assertIsNone(row["cache"]["test"])

    def test_passing_tests_can_disagree_with_output(self):
        row = self.row("imported", "move-expectation")
        self.assertFalse(row["full"]["failed"])
        self.assertEqual(risk.score(row)["wrong"], ["check", "fixed", "delta", "carry"])
        row["stdout"] = risk.NORMAL
        self.assertFalse(risk.score(row)["wrong"])

    def test_prior_failure_survives_new_selection(self):
        row = self.row("private", "changed-risk")
        self.assertEqual(row["plan"]["tests"], [REMAINING])
        self.assertEqual(row["plan"]["carried"], [SHORT])
        self.assertEqual(row["selections"]["carry"], [SHORT])
        self.assertEqual(risk.score(row)["missed"], {"fixed": [SHORT], "delta": [SHORT]})

    def test_failing_selection_can_miss_another_failure(self):
        row = self.row("private", "both-branches")
        self.assertEqual(row["selections"]["fixed"], [EXACT])
        self.assertNotIn("fixed", risk.score(row)["wrong"])
        self.assertEqual(risk.score(row)["missed"], {"fixed": [SHORT]})

    def test_empty_plan_does_not_accidentally_run_full_suite(self):
        with patch.object(risk, "project") as command:
            self.assertEqual(risk.planned_tests(None, None, None, None, []), [])
            command.assert_not_called()

    def test_pair_compares_entire_report_and_exit(self):
        for change in ({"exit": 2}, {"report": {"ok": False, "cache": {"hit": True}}}):
            fresh = dict(exit=0, report={"ok": True})
            cached = dict(exit=0, report={"ok": True, "cache": {"hit": True}})
            cached.update(change)
            with patch.object(risk, "project", side_effect=[fresh, cached]), \
                 self.assertRaisesRegex(ValueError, "cached vs clean check"):
                risk.pair(Path("copy"), None, "check")

    def test_published_rejection_is_not_a_miss(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp) / "cache/oproject-v1" / ("a" * 64)
            entry.parent.mkdir(parents=True)
            entry.touch()
            fresh = dict(exit=2, report={"stage": "check"})
            cached = dict(exit=2, report={"stage": "check", "cache": {"key": entry.name, "hit": False}})
            with patch.object(risk, "project", side_effect=[fresh, cached]), \
                 self.assertRaisesRegex(ValueError, "published rejected build"):
                risk.pair(Path(tmp) / "app", None, "build")

    def test_replay_detects_changed_results_and_missing_transitions(self):
        actual = json.loads(risk.SAVED.read_bytes())
        self.row("options", "wrong-payload")["diagnostic"]["byte"] += 1
        with self.assertRaisesRegex(ValueError, "options/wrong-payload"):
            risk.compare(actual, self.data)
        self.traces["generic"].pop()
        with self.assertRaisesRegex(ValueError, "generic"):
            risk.compare(actual, self.data)
