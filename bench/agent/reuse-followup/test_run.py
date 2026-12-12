"""Verify the stored pairs and exact fresh diagnostics without executing Oil."""

import json
import unittest
from pathlib import Path
from statistics import median
from unittest.mock import patch

from . import run


class Followup(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(run.SAVED.read_bytes(), object_pairs_hook=run.compare.unique_keys)

    def test_inputs_and_skips(self):
        frames = self.data["inputs"]["frames"]
        for name, count in (("smoke", 2), ("distance", 12), ("opaste", 28),
                            ("packet", 0), ("record", 0), ("option", 0)):
            sequence = frames[name]
            self.assertEqual([sequence[p]["skipped"] for p in run.study.PHASES],
                             [0, count, max(count - 1, 0), 0, None, 0])
            self.assertEqual(sequence["cold"]["sha256"], sequence["repeat"]["sha256"])
            self.assertNotEqual(sequence["repeat"]["sha256"], sequence["edit"]["sha256"])
            self.assertEqual(sequence["repeat"]["bytes"], sequence["edit"]["bytes"])
            self.assertEqual(sequence["resize"]["bytes"], sequence["edit"]["bytes"] + 1)
            self.assertEqual(sequence["resize"], sequence["repair"])

    def test_error_must_match_fresh_bytes(self):
        # Both variants have a zero divisor in the same function, at
        # different offsets. Replaying the other diagnostic must fail.
        lines = self.data["fresh_json"]
        for name in ("record", "option"):
            fresh = [line.encode() for line in lines[name]]
            expected = run.expected_lines(name, run.ineligible(name), fresh)
            other = lines["option" if name == "record" else "record"][4].encode()
            for mode in run.MODES:
                self.assertEqual(expected[mode], fresh)
                for bad in (fresh[3], other, fresh[4].replace(b"{", b"{ ", 1)):
                    changed = fresh.copy()
                    changed[4] = bad
                    with self.assertRaises(ValueError):
                        run.study.validate(name, mode, changed, expected[mode])
            fresh[4] = other
            with self.assertRaisesRegex(ValueError, "stale"):
                run.expected_lines(name, run.ineligible(name), fresh)

    def test_paired_session_totals(self):
        results = run.analyze(self.data)
        for job, pair in self.data["samples_ns"].items():
            totals = {s: [sum(row) for row in rows[2:]] for s, rows in pair.items()}
            changes = sorted(100 * (a - b) / b for a, b in
                             zip(totals["after"], totals["before"], strict=True))
            summary = results[job]["total"]
            self.assertEqual(summary["pairs"], 101)
            self.assertEqual(summary["paired_median_pct"], median(changes))
            self.assertEqual(summary["interval_95_pct"], [changes[40], changes[60]])
            self.assertEqual(summary["wins"], sum(value < 0 for value in changes))

    def test_reject_unpinned_checker(self):
        # The committed versions differ. Pulling the base in place of
        # the candidate must fail before any checker is built.
        with patch.object(run, "AFTER", run.BASE):
            with self.assertRaisesRegex(ValueError, "updated checker source changed"):
                run.analyze(self.data)
        # A matching report header cannot excuse a different source digest.
        self.data["inputs"]["after_checker_sha256"] = "0" * 64
        with patch.object(run, "AFTER_SHA256", "0" * 64):
            with self.assertRaisesRegex(ValueError, "updated checker source changed"):
                run.analyze(self.data)

    def test_analysis_uses_archived_checker_only(self):
        read = Path.read_bytes
        checkout = run.selfhost.ROOT / run.study.CHECKER

        def archived_only(path):
            self.assertNotEqual(path.parent, checkout, f"read live checker file {path}")
            return read(path)

        with patch.object(Path, "read_bytes", archived_only):
            run.analyze(self.data)

    def test_reject_drift(self):
        report = self.data
        samples = report["samples_ns"]["packet/default"]
        for obj, key, bad, reason in [
            (report["pair_order_first_side"][0], 0, "unknown/after", "schedule"),
            (report["environment"], "affinity", [0, 1], "affinity"),
            (report["inputs"], "base_commit", "0" * 40, "input"),
            (report["inputs"], "after_checker_sha256", "1" * 64, "input"),
            (report["inputs"]["frames"]["record"]["repeat"], "skipped", 501, "reuse"),
            (report["binary_sha256"], "fresh", "2" * 64, "compiler"),
            (report["fresh_json"]["distance"], 4, report["fresh_json"]["distance"][3], "diagnostic"),
            (samples, "before", samples["before"][:-1], "rounds"),
            (samples["after"][0], 2, False, "nanoseconds"),
            (samples["after"][2], 5, -1, "nanoseconds"),
        ]:
            with self.subTest(key=key):
                original = obj[key]
                obj[key] = bad
                try:
                    with self.assertRaisesRegex(ValueError, reason):
                        run.analyze(report)
                finally:
                    obj[key] = original


if __name__ == "__main__":
    unittest.main()
