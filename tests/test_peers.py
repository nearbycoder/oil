"""Verify the saved peer study without running the measured commands."""

import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from statistics import median
from unittest.mock import patch
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

peers = importlib.import_module("bench.updates.check-peers")


class PeerReports(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(peers.SAVED.read_bytes())

    def test_saved_rounds(self):
        report = peers.check(peers.SAVED)
        totals = {"native": 0, "blood": 0}
        for name, row in self.data["results"].items():
            saved = report["results"][name]
            after = row["tools"]["after"]["samples_ns"]
            for kind in totals:
                label = row[kind]
                baseline = row["tools"][label]["samples_ns"]
                differences = sorted(a - b for a, b in zip(after, baseline, strict=True))
                self.assertEqual(saved["median_ms"][label], median(baseline) / 1e6)
                pair = saved["after_minus"][label]
                self.assertEqual(pair["wins"], sum(d < 0 for d in differences))
                self.assertAlmostEqual(pair["median_ms"], median(differences) / 1e6)
                for bound, rank in zip(pair["interval_95_ms"], (22, 38), strict=True):
                    self.assertAlmostEqual(bound, differences[rank] / 1e6)
                    self.assertLess(bound, 0)
                totals[kind] += pair["wins"]
        self.assertEqual(totals, {"native": 295, "blood": 272})

    def test_missing_blood_is_explained_in_earlier_reports(self):
        for name in ("commands.json", "command-followup.json"):
            report = peers.check(peers.SAVED.with_name(name))
            self.assertTrue(report["archive_verified"])
            ofd = report["results"]["ofd"]
            self.assertEqual(ofd["blood_skip"], "not installed")
            self.assertEqual(set(ofd["after_minus"]), {"before", "fd"})

    def test_smoke_run_cannot_estimate_an_interval(self):
        data = self.data
        data["runs"] = 1
        data["order"] = data["order"][:data["warmups"] + 1]
        for row in data["results"].values():
            tools = row["tools"]
            for tool in tools.values():
                tool["samples_ns"] = tool["samples_ns"][:1]
                tool["median_ms"] = tool["samples_ns"][0] / 1e6
            row["paired_after_minus_before"] = peers.run.gaps.paired_wall(
                [[tools["after"]["median_ms"]]], [[tools["before"]["median_ms"]]]
            )
        summary = peers.analyze(data)
        for row in summary.values():
            for pair in row["after_minus"].values():
                self.assertIsNone(pair["interval_95_ms"])

    def test_inconsistent_reports(self):
        data = self.data
        row = data["results"]["odu"]
        blood = row["tools"]["bdu"]
        source = data["compilers"]["before"]["source_sha256"]["ogrep"]
        for obj, key, value, reason in [
            (data, "schema", "other", "study"),
            (data["environment"], "child_environment", {}, "environment"),
            (data["order"][0], 1, "bad/peer", "schedule"),
            (data["inputs"]["tree"], "files", 0, "inputs"),
            (source, "tools/ogrep/main.oil", "0" * 64, "pinned build"),
            (row, "output_sha256", "f" * 64, "oracle"),
            (row, "blood_skip", "not installed", "Blood"),
            (row, "native", "fd", "native"),
            (row, "tools", dict(row["tools"], other={}), "participants"),
            (blood, "command", ["bdu", "."], "command"),
            (blood, "executable_sha256", "a" * 64, "pin"),
            (blood, "version", "bdu 0.0", "pin"),
            (blood["warmups_ns"], 1, False, "nanoseconds"),
            (blood, "samples_ns", blood["samples_ns"][:-1], "durations"),
            (blood, "median_ms", 1, "median"),
            (row["paired_after_minus_before"], "wins", 1, "paired statistics"),
            (row["paired_after_minus_before"], "interval_95_ms", None, "paired statistics"),
        ]:
            with self.subTest(field=key):
                old = obj[key]
                obj[key] = value
                try:
                    with self.assertRaisesRegex(ValueError, reason):
                        peers.analyze(data)
                finally:
                    obj[key] = old

    def test_archive_pin_covers_warmups_but_allows_new_runs_elsewhere(self):
        self.data["results"]["ogrep"]["tools"]["rg"]["warmups_ns"][0] += 1
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / peers.SAVED.name
            file.write_text(json.dumps(self.data))
            self.assertFalse(peers.check(file)["archive_verified"])
            with patch.object(peers, "SAVED", file), self.assertRaisesRegex(ValueError, "archive"):
                peers.check(file)
            file.write_text('{"runs": 61, "runs": 10}')
            with self.assertRaisesRegex(ValueError, "duplicate"):
                peers.check(file)


if __name__ == "__main__":
    unittest.main()
