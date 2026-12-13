"""Replay both toolchains and exercise the sampling and evidence checks."""

from collections import Counter
from copy import deepcopy
import io
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import builds, editor, run


class Statistics(unittest.TestCase):
    def test_balanced_adjacent_pairs(self):
        rounds = list(run.schedule())[run.WARMUPS:]
        self.assertEqual(len(rounds), run.ROUNDS)
        for row in rounds:
            self.assertCountEqual([job for job, phases in row], builds.JOBS)
        for job in builds.JOBS:
            orders = Counter(dict(row)[job] for row in rounds)
            self.assertEqual(len(orders), 12)
            self.assertEqual(set(orders.values()), {3})
            for phases in orders:
                self.assertCountEqual(phases, builds.PHASES)
                self.assertEqual(abs(phases.index("clean") - phases.index("first")), 1)

    def test_paired_median_and_interval(self):
        # Pair before sorting. The difference of the two medians would be zero.
        result = run.pairing([2, 3, 4, 5, 6, 7], [1, 2, 3, 6, 100, 6])
        self.assertEqual(result["medianNs"], 1)
        self.assertEqual(result["wins"], 2)
        self.assertEqual(result["interval95Ns"], [-94, 1])
        self.assertEqual(result["outcome"], "inconclusive")
        self.assertEqual(run.pairing([10]*8, [5]*8)["outcome"], "regression")
        self.assertEqual(run.pairing([2]*8, [8]*8)["speedup"], 4)

    def test_nearest_rank(self):
        self.assertEqual(editor.latency(range(1, 21))["p95Ns"], 19)
        self.assertEqual(editor.latency(range(1, 22))["p95Ns"], 20)
        self.assertFalse(editor.latency([50_000_000])["targetMet"])

    def test_utf8_and_version(self):
        packet = editor.frame("test", dict(text="Å"))
        self.assertEqual(editor.read(io.BytesIO(packet))["params"]["text"], "Å")
        event = dict(uri="file:///a.oil", version=1, diagnostics=[])
        stream = io.BytesIO(editor.frame("textDocument/publishDiagnostics", event))
        proc = SimpleNamespace(stdout=stream, stdin=io.BytesIO())
        base = SimpleNamespace(paths=["a.oil"], folder=Path("/"))
        client = editor.Client(proc, base)
        client.versions["a.oil"] = 1
        with patch("signal.alarm"), self.assertRaisesRegex(ValueError, "diagnostic version"):
            client.update("a.oil", "", {})


class Recording(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = run.read(run.HERE / "builds.json")
        cls.editor = run.read(run.HERE / "editor.json")

    def test_build_replay(self):
        run.run("builds", self.build)

    def test_editor_replay(self):
        run.run("editor", self.editor)

    def test_archive_lineage(self):
        for name, records in self.build["audit"].items():
            base = records["base"]["archive"]
            for edit in builds.fixtures.EDITS[1:]:
                row = records[edit]
                self.assertEqual(row["archives"]["parent"], base)
                if edit in builds.oracle.REJECTIONS:
                    self.assertEqual(row["archives"]["first"], base)
                    self.assertEqual(row["archives"]["repeat"], base)
                    self.assertIsNone(row["reuse"]["first"])
                else:
                    self.assertEqual(row["reuse"]["cold"]["reused"], 0)
                    self.assertEqual(row["reuse"]["repeat"]["key"], row["reuse"]["first"]["key"])
            self.assertEqual(records["rollback"]["parent"], "failed")
            self.assertEqual(records["bad-test"]["tests"]["report"]["failed"], 1)
            for label in builds.STALE:
                row = records[label]
                self.assertNotEqual(row["archives"]["parent"], base)
                self.assertEqual(row["reuse"]["first"]["reused"], 0)
                self.assertGreater(row["reuse"]["repeat"]["reused"], 0)
                self.assertEqual(row["rejection"], records["bad-effect"]["build"])

    def test_missing_and_invalid_samples(self):
        raw = deepcopy(self.build["samplesNs"])
        raw.pop("large/failed")
        with self.assertRaises(ValueError):
            run.summarize_builds(raw)
        raw = deepcopy(self.build["samplesNs"])
        raw["small/stale-compiler"]["first"][0] = True
        with self.assertRaises(ValueError):
            run.summarize_builds(raw)
        raw = deepcopy(self.editor["samplesNs"])
        raw["large"]["undo/failed/tickets.oil"].pop()
        with self.assertRaises(ValueError):
            editor.summarize(raw)

    def test_markdown(self):
        from .report import markdown
        self.assertEqual(markdown(self.build, self.editor), (run.HERE / "results.md").read_text())

    def test_corrupted_recording(self):
        saved = deepcopy(self.build)
        saved["audit"]["large"]["constant"]["build"]["map"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "audit"):
            run.verify_recording(self.build, saved)
        saved = deepcopy(self.editor)
        saved["summary"]["large"]["changes"]["p95Ns"] = 1
        with self.assertRaisesRegex(ValueError, "summary"):
            run.verify_recording(self.editor, saved)
