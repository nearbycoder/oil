"""Exercise the collector's analysis and the independent offline archive checks."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import run, verify


class ProjectEdits(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(verify.SAVED.read_bytes(), object_pairs_hook=run.compare.unique_keys)
        self.readme = verify.SAVED.with_name("README.md").read_text(encoding="utf-8")

    def test_balance(self):
        rows = list(run.schedule())
        verify.check_schedule(rows)
        with self.assertRaisesRegex(ValueError, "rounds"):
            verify.check_schedule(rows[1:])
        with self.assertRaisesRegex(ValueError, "phase order"):
            verify.check_schedule([rows[0][1:], *rows[1:]])
        with self.assertRaisesRegex(ValueError, "schedule"):
            verify.check_schedule([rows[1], rows[0], *rows[2:]])
        with self.assertRaisesRegex(ValueError, "permutations"):
            verify.check_schedule([*rows[:-1], rows[-2]])
        versions = rows[-1][0][2]
        versions.reverse()
        with self.assertRaisesRegex(ValueError, "unbalanced"):
            verify.check_schedule(rows)
        versions[1] = versions[0]
        with self.assertRaisesRegex(ValueError, "driver pair"):
            verify.check_schedule(rows)

    def test_recording(self):
        data = self.data
        samples = data["samples_ns"]
        self.assertEqual(data["samples_sha256"], run.graph.sample_digest(samples))
        self.assertEqual(data["summary"], run.summarize(samples))
        for job in run.JOBS:
            parent, edited = (samples[job][v]["changed"] for v in run.DRIVERS)
            result = data["summary"][job]["edited_vs_parent"]["changed"]
            self.assertEqual(result["wins"], sum(a < b for a, b in zip(edited, parent, strict=True)))
        samples[run.JOBS[0]]["edited"]["changed"].pop()
        with self.assertRaises(ValueError):
            run.summarize(samples)

    def test_archive(self):
        with (
            patch.object(run.gaps, "paired_wall", side_effect=AssertionError("used collector statistics")),
            patch.object(subprocess, "run", side_effect=AssertionError("launched subprocess")),
        ):
            detail = verify.verify(self.data, self.readme)
        self.assertIn("18 snapshots and 1,920 measurements", detail)
        self.assertIn("227 of 240", detail)

    def reject_changes(self, changes):
        for obj, key, value, message in changes:
            with self.subTest(field=key, error=message):
                old, obj[key] = obj[key], value
                try:
                    with self.assertRaisesRegex(ValueError, message):
                        verify.verify(self.data, self.readme)
                finally:
                    obj[key] = old

    def test_workload_and_audit(self):
        d = self.data
        diamond, protocol = d["audit"]["diamond"], d["audit"]["protocol"]
        self.reject_changes([
            (d, "schema", "oil.project-graph.v1", "schema"),
            (d["study"]["inputs"], "seed", "a" * 64, "inputs.seed"),
            (d["study"]["scripts"], "edited", d["study"]["scripts"]["parent"], "scripts.edited"),
            (d["study"], "shuffle", 0, "shuffle"),
            (d["study"], "rounds", 24.0, "rounds"),
            (d["environment"], "cpu", "", "environment.cpu"),
            (d["identities"], "parent", 17, "identities.parent"),
            (diamond["signature"], "lock", diamond["base"]["lock"], "signature.lock"),
            (diamond["constant"], "image", diamond["base"]["image"], "constant.image.sha256"),
            (protocol["signature"]["image"], "bytes", 1, "signature.image.bytes"),
            (protocol["private"], "stdout", protocol["base"]["stdout"], "private.stdout"),
            (diamond["base"]["check"], "reused", False, "check.reused"),
            (protocol["constant"]["check"], "tokens", 61798, "check.tokens"),
            (diamond["renamed"]["baseline"], "missing", [], "baseline.missing"),
            (protocol["renamed"]["baseline"]["added"][0], "name", "test_api", "added.*name"),
            (protocol["bad-signature"]["check"], "ok", 0, "check.ok"),
            (diamond["bad-test"]["check"]["diagnostics"][0], "combinedByte", 0, "combinedByte"),
            (protocol["bad-private"]["check"], "diagnostics", [], "diagnostics"),
            (diamond, "bad-constant", dict(diamond["bad-constant"], image=diamond["base"]["image"]), "fields"),
        ])

    def test_measurements_and_paired_statistics(self):
        d = self.data
        samples = d["samples_ns"]
        row = samples["diamond/constant"]
        values = row["parent"]["changed"]
        result = d["summary"]["protocol/bad-signature"]
        self.reject_changes([
            (d, "samples_ns", dict(samples, extra=row), "samples_ns"),
            (samples, "diamond/constant", {"edited": row["edited"]}, "fields"),
            (row, "edited", dict(row["edited"], repeat=values), "fields"),
            (row["parent"], "changed", values[:-1], "24 durations"),
            *((values, 0, v, "nanoseconds") for v in (True, 0, -1, 1.5, 2**63, float("inf"), None)),
            (values, 0, values[0] + 1, "samples_sha256"),
            (result["parent"]["median_ms"], "warm", 0, "median_ms.warm"),
            (result["edited"]["changed_vs_clean"], "wins", True, "changed_vs_clean.wins"),
            (result["edited_vs_parent"]["clean"], "ties", False, "clean.ties"),
            (result["edited_vs_parent"]["changed"], "median_ms", 0.0, "changed.median_ms"),
            (result["edited_vs_parent"]["cold"]["interval_95_ms"], 1, 0.0, "cold.interval_95_ms"),
        ])
        # Even a self-consistent rewrite of the samples isn't this recording.
        values.reverse()
        d["samples_sha256"] = run.graph.sample_digest(samples)
        d["summary"] = run.summarize(samples)
        with self.assertRaisesRegex(ValueError, "published sample digest"):
            verify.verify(d, self.readme)

    def test_sign_interval_with_a_tie(self):
        # Differences from +13 down to -10 ms, with a tie at zero.
        after = [v * 1_000_000 for v in range(24, 0, -1)]
        self.assertEqual(verify.paired(after, [11_000_000] * 24),
                         dict(wins=10, ties=1, losses=13, median_ms=1.5, interval_95_ms=[-4.0, 7.0]))

    def test_readme_drift(self):
        for claim in ("227 of 240", "2.10 to 2.54", "4.10–5.24", "1,920", "1,536", "rejected 8",
                      "8.86 → 8.18", "-1.39, -0.84"):
            with self.subTest(claim=claim), self.assertRaisesRegex(ValueError, "README"):
                verify.verify(self.data, self.readme.replace(claim, "changed"))

    def test_duplicate_key_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invalid.json"
            path.write_text('{"audit":{"diamond":{}, "diamond":{}}}')
            result = subprocess.run([sys.executable, "-OB", "-m", verify.__name__, path],
                                    capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("duplicate JSON key 'diamond'", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
