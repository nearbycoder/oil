"""Exercise the general-command comparison without running any benchmarks."""

import copy
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bench import gaps


def timings(wall):
    return {
        "samples": [[wall + 1, 0, 8], [wall - 1, 2, 4], [wall, 1, 6]],
        "median": [wall, 1, 6],
    }


def study():
    # Use real task names and commands, with small, predictable measurements.
    run = json.loads(gaps.BASE.read_text())
    run["environment"]["runs"] = 3
    for row in run["results"].values():
        for name, tool in row["tools"].items():
            tool.update(timings(100 if name == "oil" else 110))
    return run


class Comparisons(unittest.TestCase):
    def setUp(self):
        self.baseline = study()
        self.candidate = copy.deepcopy(self.baseline)

    def compare(self, margin=5):
        return {r["task"]: r for r in gaps.analyze(self.candidate, self.baseline, margin)}

    def test_oil_candidate_can_change(self):
        self.candidate["environment"]["versions"]["oil"] = "oil next"
        self.candidate["environment"]["compiler_sha256"] = "new build"
        self.candidate["results"]["count"]["tools"]["oil"]["executable_sha256"] = "new tool"
        rows = self.compare()
        self.assertEqual(rows.keys(), self.baseline["results"].keys())
        self.assertTrue(all(row["ahead"] and not row["regression"] for row in rows.values()))

    def test_identical_output_cannot_mask_a_changed_input(self):
        meta = self.candidate["environment"]
        meta["inputs"]["events"]["sha256"] = "different"
        with self.assertRaisesRegex(ValueError, "inputs"):
            self.compare()
        meta["inputs"] = copy.deepcopy(self.baseline["environment"]["inputs"])
        meta["files"] += 1
        with self.assertRaisesRegex(ValueError, "files"):
            self.compare()

    def test_margin_is_strict_and_uses_unrounded_times(self):
        oil = self.candidate["results"]["count"]["tools"]["oil"]
        oil.update(timings(105))
        self.assertFalse(self.compare()["count"]["regression"])
        self.assertTrue(self.compare(0)["count"]["regression"])
        oil.update(timings(105.001))
        row = self.compare()["count"]
        self.assertTrue(row["ahead"])
        self.assertEqual(row["change_pct"], 5.0)
        self.assertTrue(row["regression"])
        self.assertFalse(self.compare(6)["count"]["regression"])

    def test_losing_a_lead_even_with_faster_oil(self):
        tools = self.candidate["results"]["count"]["tools"]
        tools["oil"].update(timings(95))
        for peer in (95, 94):
            with self.subTest(blood=peer):
                tools["bgrep"].update(timings(peer))
                row = self.compare(100)["count"]
                self.assertEqual(row["change_pct"], -5)
                self.assertEqual(row["gap_ms"], 95 - peer)
                self.assertFalse(row["ahead"])
                self.assertTrue(row["regression"])

    def test_previous_tie_or_loss_is_not_a_lead(self):
        self.candidate["results"]["count"]["tools"]["bgrep"].update(timings(99))
        for peer in (100, 99):
            with self.subTest(blood=peer):
                self.baseline["results"]["count"]["tools"]["bgrep"].update(timings(peer))
                row = self.compare()["count"]
                self.assertFalse(row["ahead"])
                self.assertFalse(row["regression"])

    def test_invalid_margin(self):
        for value in (-0.01, math.inf, -math.inf, math.nan, True, None, "5"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "margin"):
                self.compare(value)

    def test_environment(self):
        meta = self.candidate["environment"]
        for key, value in [
            ("platform", "other platform"),
            ("columns", ["cpu_ms", "wall_ms", "peak_rss_KiB"]),
            ("suite", "specialized"),
            ("core", meta["core"] + 1),
            ("cpu", "other cpu"),
            ("warmups", meta["warmups"] + 1),
            ("runs", meta["runs"] + 1),
            ("runs", 0),
        ]:
            with self.subTest(key=key):
                original, meta[key] = meta[key], value
                with self.assertRaisesRegex(ValueError, key):
                    self.compare()
                meta[key] = original

    def test_blood_and_native_versions(self):
        versions = self.candidate["environment"]["versions"]
        for name in ("bgrep", "rg", "bfd", "fd", "bdu", "du", "bjq", "jq", "bawk", "awk"):
            with self.subTest(name=name):
                old = versions.pop(name)
                with self.assertRaisesRegex(ValueError, f"version for {name}"):
                    self.compare()
                versions[name] = "other release"
                with self.assertRaisesRegex(ValueError, f"{name} version"):
                    self.compare()
                versions[name] = old

    def test_incomplete_studies_even_when_both_omit_the_same_task(self):
        del self.baseline["results"]["names"]
        with self.assertRaisesRegex(ValueError, "baseline.*missing tasks.*names"):
            self.compare()
        del self.candidate["results"]["names"]
        with self.assertRaisesRegex(ValueError, "candidate.*missing tasks.*names"):
            self.compare()
        self.baseline["results"].clear()
        self.candidate["results"].clear()
        with self.assertRaisesRegex(ValueError, "missing tasks"):
            self.compare()

    def test_output_command_and_participant_identity(self):
        row = self.candidate["results"]["count"]
        row["sha256"] = "different"
        with self.assertRaisesRegex(ValueError, "output.*count"):
            self.compare()
        row["sha256"] = self.baseline["results"]["count"]["sha256"]
        row["tools"]["rg"]["command"].append("extra")
        with self.assertRaisesRegex(ValueError, "command.*count/rg"):
            self.compare()
        del row["tools"]["rg"]
        with self.assertRaisesRegex(ValueError, "count.*participants"):
            self.compare()

    def test_medians_in_both_runs_for_all_tools_and_columns(self):
        for label, run in [("candidate", self.candidate), ("baseline", self.baseline)]:
            for name, tool in run["results"]["count"]["tools"].items():
                for index, column in enumerate(gaps.COLUMNS):
                    with self.subTest(run=label, tool=name, column=column):
                        tool["median"][index] += 1
                        with self.assertRaisesRegex(ValueError, f"{label} count/{name}.*{column}"):
                            self.compare()
                        tool["median"][index] -= 1

    def test_malformed_measurements_in_either_run(self):
        for label, run in [("candidate", self.candidate), ("baseline", self.baseline)]:
            tool = run["results"]["count"]["tools"]["rg"]
            for field, bad in [
                ("samples", []),
                ("samples", None),
                ("samples", tool["samples"][:-1]),
                ("median", None),
                ("median", [110]),
                ("median", [110, 1, 6, 7]),
                ("median", [110, True, 6]),
                ("median", [110, 1, math.inf]),
            ]:
                with self.subTest(run=label, field=field, value=bad):
                    original, tool[field] = tool[field], bad
                    with self.assertRaisesRegex(ValueError, f"{label} count/rg.*{field}"):
                        self.compare()
                    tool[field] = original

    def test_bad_sample_cannot_hide_outside_the_median(self):
        samples = self.baseline["results"]["count"]["tools"]["bgrep"]["samples"]
        for sample in (
            None,
            [],
            [111, 0],
            [111, 0, 8, 4],
            [False, 0, 8],
            [111, "0", 8],
            [0, 0, 8],
            [-1, 0, 8],
            [111, -1, 8],
            [111, 0, -1],
            [math.inf, 0, 8],
            [111, -math.inf, 8],
            [111, 0, math.nan],
        ):
            with self.subTest(sample=sample):
                samples[0] = sample
                with self.assertRaisesRegex(ValueError, "baseline count/bgrep sample 1"):
                    self.compare()

    def test_even_sample_count(self):
        for run in (self.baseline, self.candidate):
            run["environment"]["runs"] = 2
            for row in run["results"].values():
                for tool in row["tools"].values():
                    tool["samples"] = [[100, 0, 8], [101, 1, 4]]
                    tool["median"] = [100.5, 0.5, 6]
        self.assertEqual(self.compare()["count"]["oil_ms"], 100.5)


class CommandLine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.candidate = study()
        self.baseline = copy.deepcopy(self.candidate)

    def invoke(self, *args, status=0, defaults=False):
        paths = []
        if not defaults:
            run, base = self.root / "run.json", self.root / "base.json"
            run.write_text(json.dumps(self.candidate))
            base.write_text(json.dumps(self.baseline))
            paths = [run, "--baseline", base]
        result = subprocess.run(
            [sys.executable, gaps.__file__, *paths, *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        if status == 2:
            self.assertEqual(result.stdout, "")
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_default_json_against_checked_in_run(self):
        rows = json.loads(self.invoke(defaults=True))
        self.assertEqual({r["task"] for r in rows}, gaps.CASES.keys())
        self.assertTrue(all(not r["regression"] and r["change_pct"] == 0 for r in rows))
        self.assertEqual(rows, sorted(rows, key=lambda r: -r["gap_ms"]))

    def test_reports_rank_losses_and_preserve_regression_status(self):
        results = self.candidate["results"]
        results["dense"]["tools"]["oil"].update(timings(115))
        results["sum"]["tools"]["bawk"].update(timings(60))
        results["count"]["tools"]["bgrep"].update(timings(100))
        rows = json.loads(self.invoke("--format", "json", status=1))
        self.assertEqual([r["task"] for r in rows[:3]], ["sum", "dense", "count"])
        self.assertEqual(
            rows[0],
            {
                "task": "sum",
                "oil_ms": 100,
                "blood_ms": 60,
                "gap_ms": 40,
                "change_pct": 0.0,
                "ahead": False,
                "regression": True,
            },
        )
        report = self.invoke("--format", "markdown", status=1)
        self.assertEqual(report, self.invoke("--markdown", status=1))
        table = [line for line in report.splitlines() if line.startswith("|")]
        self.assertIn("Gap (ms)", table[0])
        self.assertEqual(
            [line.split("|")[1].strip() for line in table[2:]], [r["task"] for r in rows]
        )
        self.assertIn("+40.0000 | +0.00% | Blood | yes |", table[2])
        self.assertIn("+5.0000 | +15.00% | Blood | yes |", table[3])
        self.assertIn("Tie | yes |", table[4])
        self.assertIn("Oil | no |", table[-1])

    def test_lost_lead_alone_fails_even_with_large_margin(self):
        self.candidate["results"]["count"]["tools"]["bgrep"].update(timings(100))
        rows = json.loads(self.invoke("--margin", "100", status=1))
        self.assertEqual([r["task"] for r in rows if r["regression"]], ["count"])
        self.assertTrue(all(r["change_pct"] == 0 for r in rows))

    def test_margin_and_require_wins_are_independent(self):
        self.candidate["environment"]["versions"]["oil"] = "candidate"
        self.candidate["results"]["count"]["tools"]["oil"].update(timings(106))
        self.invoke(status=1)
        self.invoke("--margin", "6", "--require-wins")
        for run in (self.candidate, self.baseline):
            run["results"]["dense"]["tools"]["bgrep"].update(timings(100))
        self.invoke("--margin", "6")
        self.invoke("--margin", "6", "--require-wins", "--markdown", status=1)

    def test_invalid_margins(self):
        for margin in ("-1", "nan", "inf", "-inf"):
            with self.subTest(margin=margin):
                error = self.invoke(f"--margin={margin}", status=2)
                self.assertIn("margin must be finite and nonnegative", error)

    def test_invalid_studies_report_the_problem_without_partial_output(self):
        for field, value in [
            ("platform", "other platform"),
            ("columns", ["cpu_ms", "wall_ms", "peak_rss_KiB"]),
        ]:
            with self.subTest(field=field):
                self.candidate = study()
                self.candidate["environment"][field] = value
                self.assertIn(field, self.invoke(status=2))
        for name in ("bawk", "awk"):
            with self.subTest(name=name):
                self.candidate = study()
                self.candidate["environment"]["versions"][name] = "new release"
                error = self.invoke("--markdown", status=2)
                self.assertIn(f"{name} version", error)
                self.assertIn("new release", error)
        self.candidate = study()
        del self.candidate["results"]["sum"]
        self.assertIn("missing tasks: sum", self.invoke(status=2))
        self.candidate = study()
        self.candidate["results"]["sum"]["tools"]["oil"]["median"][0] = 1
        self.assertIn("sum/oil: invalid wall_ms median", self.invoke(status=2))
        self.candidate = study()
        self.baseline["results"]["sum"]["tools"]["awk"]["samples"][0][1] = math.inf
        self.assertIn("baseline sum/awk sample 1: invalid cpu_ms", self.invoke(status=2))

    def test_details_include_all_three_tools_and_original_costs(self):
        tools = self.candidate["results"]["count"]["tools"]
        for i, name in enumerate(("oil", "bgrep", "rg"), 1):
            for sample in tools[name]["samples"] + [tools[name]["median"]]:
                sample[1:] = [10 * i, 512 * i]
        data = json.loads(self.invoke("--details"))
        row = next(r for r in data if r["task"] == "count")
        self.assertEqual(row["cpu_ms"], dict(oil=10, oil_baseline=1, blood=20, native=30))
        self.assertEqual(row["peak_rss_KiB"], dict(oil=512, oil_baseline=6, blood=1024, native=1536))
        self.assertIsNone(row["paired_wall"]["interval_95_ms"])
        text = self.invoke("--details", "--markdown")
        self.assertIn("Too few rounds", text)
        self.assertIn("Median peak RSS (KiB)", text)
        self.assertIn("| count | 10 | 1 | 20 | 30 |", text)
        self.assertNotIn("paired_wall", json.loads(self.invoke())[0])

    def test_details_distinguish_native_losses_and_unchanged_binaries(self):
        tools = self.candidate["results"]["count"]["tools"]
        tools["oil"].update(timings(106))
        tools["rg"].update(timings(90))
        for digest, same in [(tools["oil"]["executable_sha256"], True), ("changed", False), ("", None)]:
            tools["oil"]["executable_sha256"] = digest
            rows = json.loads(self.invoke("--details", status=1))
            row = next(r for r in rows if r["task"] == "count")
            self.assertIs(row["same_oil_binary"], same)
            self.assertEqual(row["native_ms"], 90)
            self.assertEqual(row["paired_wall"]["wins"], 3)
            self.assertEqual(row["paired_native"]["losses"], 3)
            text = self.invoke("--details", "--markdown", status=1)
            self.assertIn("Oil minus native", text)
            self.assertEqual("unchanged Oil executable" in text, bool(same))

    def test_paired_gap_uses_rounds_and_tolerates_outliers(self):
        def paired(a, b):
            return gaps.paired_wall([[x] for x in a], [[x] for x in b])

        row = paired([1, 11, 20, 22, 35, 90], [1, 13, 19, 21, 38, 70])
        self.assertEqual(row["interval_95_ms"], [-3, 20])
        self.assertEqual(row["median_ms"], 0.5)
        self.assertEqual([row[k] for k in ("wins", "ties", "losses")], [2, 1, 3])
        row = paired([1] * 30 + [10**9], [2] * 31)
        self.assertEqual(row["interval_95_ms"], [-1, -1])
        self.assertEqual(row["losses"], 1)
        row = paired([3] * 31, [3] * 31)
        self.assertEqual(row["interval_95_ms"], [0, 0])
        self.assertEqual(row["ties"], 31)
        self.assertEqual(paired(range(1, 32), [1] * 31)["interval_95_ms"], [9, 21])
