"""Offline checks for the saved study, including every pair and both tables."""

import json
import tempfile
import unittest
from pathlib import Path
from statistics import median
from unittest.mock import patch

from . import check, run


class Study(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(check.SAVED.read_bytes(), object_pairs_hook=check.compare.unique_keys)
        cls.stats = check.analyze(cls.data)
        cls.steps = json.loads(check.SAVED.with_name("steps.json").read_bytes(),
                               object_pairs_hook=check.compare.unique_keys)
        cls.followup = check.analyze(cls.steps)

    def test_all_intervals_and_tables(self):
        for suite, count in (("default", 34), ("signed", 4), ("steps", 15)):
            data = (self.steps if suite == "steps" else self.data)[suite]
            stats = (self.followup if suite == "steps" else self.stats)[suite]
            self.assertEqual(len(data["results"]), count)
            self.assertEqual((data["runs"], data["warmups"]), (201, 2))
            order = [dict(s.rsplit("/", 1) for s in row) for row in data["pair_order_first_side"][2:]]
            for key, pair in data["results"].items():
                for metric, row in stats["results"][key].items():
                    if metric == "probe_total":
                        old, new = ([sum(pair[side][k]["samples_ns"][i] for k in run.integrated.PHASES)
                                     for i in range(201)] for side in ("before", "after"))
                    else:
                        old, new = (pair[s][metric]["samples_ns"] for s in ("before", "after"))
                    delta = [a - b for b, a in zip(old, new, strict=True)]
                    pct = [100 * d / b for d, b in zip(delta, old, strict=True)]
                    self.assertEqual(row["wins"], sum(d < 0 for d in delta))
                    self.assertEqual(row["ties"], delta.count(0))
                    self.assertEqual(row["losses"], sum(d > 0 for d in delta))
                    for unit, values in (("ms", [d / 1e6 for d in delta]), ("pct", pct)):
                        ordered = sorted(values)
                        self.assertEqual(row["paired_median_" + unit], ordered[100])
                        self.assertEqual(row["interval_95_" + unit], [ordered[86], ordered[114]])
                    self.assertEqual(row["status"] == "regression", sorted(pct)[86] > 5)
                    if metric == "build":
                        for first in ("before", "after"):
                            changes = [p for p, o in zip(pct, order, strict=True) if o[key] == first]
                            self.assertEqual(row["median_pct_by_first_side"][first], median(changes))
        expected = check.SAVED.with_name("results.md").read_text()
        self.assertEqual(check.markdown(self.data, self.stats), expected)
        expected = check.SAVED.with_name("steps.md").read_text()
        self.assertEqual(check.markdown(self.steps, self.followup), expected)

    def test_findings(self):
        original = self.stats["default"]["summary"]
        self.assertEqual((original["wins"], original["ties"], original["losses"]), (253, 0, 6581))
        self.assertEqual(len(original["slower"]), 33)
        self.assertEqual(original["regression"], ["deep_chain-forward/linux-x64"])
        self.assertCountEqual(original["includes_margin"], ["fanout-forward/linux-x64", "deep_chain/linux-x64"])
        rows = self.stats["default"]["results"].values()
        self.assertEqual(sum(r["declarations"]["status"] == "regression" for r in rows), 17)
        self.assertTrue(all(r["read"]["status"] == "inconclusive" for r in rows))
        signed = self.stats["signed"]["summary"]
        self.assertEqual((signed["wins"], signed["ties"], signed["losses"]), (397, 0, 407))
        self.assertEqual(signed["slower"], ["arithmetic/linux-x64"])
        self.assertEqual(signed["faster"], ["arithmetic/linux-arm64"])
        self.assertEqual(len(signed["inconclusive"]), 2)
        repeat = self.followup["steps"]["summary"]
        self.assertEqual(repeat["ties"], 1)
        self.assertCountEqual(repeat["regression"], ["repeat/deep_chain-forward/linux-x64",
                                                     "repeat/fanout-forward/linux-x64"])
        self.assertEqual(repeat["includes_margin"], ["repeat/deep_chain/linux-x64"])
        self.assertEqual(set(self.steps["outputs"]), set(original["regression"] + original["includes_margin"]))
        for key, image in self.steps["outputs"].items():
            self.assertEqual(image, self.data["outputs"][key])

    def test_published_changes(self):
        readme = check.SAVED.with_name("README.md").read_text()
        for name in run.FOCUS:
            key = name + "/linux-x64"
            full = self.stats["default"]["results"][key]["build"]
            repeated = self.followup["steps"]["results"]["repeat/" + key]["build"]
            cells = [check.integrated.change(row, pct=True) for row in (full, repeated)]
            self.assertIn(f"| `{name}` | " + " | ".join(cells) + " |", readme)
        for name, inputs in self.data["signed_inputs"].items():
            self.assertIn(f"{inputs['lines']:,}", readme, name)

    def test_reject_bad_evidence(self):
        data = self.data
        defaults, signed = data["default"], data["signed"]
        seed = defaults["results"]["oil/linux-x64"]["after"]
        extras = signed["results"]["guards/linux-arm64"]["before"]
        with tempfile.TemporaryDirectory() as tmp:
            prepared = run.prepare(Path(tmp))
        with patch.object(run, "prepare", return_value=prepared):
            for obj, key, value, message in [
                (data, "failures", ["bad image"], "failed study"),
                (data["environment"], "affinity", [6, 22], "affinity"),
                (data["environment"], "core", 22, "affinity"),
                (data["environment"], "signed_start", "2000-01-01T00:00:00+00:00", "environment"),
                (data["inputs"]["ofmt"], "files", [], "inputs"),
                (data["signed_inputs"]["guards"], "lines", 0, "signed_inputs"),
                (data["outputs"]["oil/linux-arm64"], "bytes", 1, "outputs"),
                (data["pairs"]["signed"], 0, run.BASE, "pairs"),
                (data["compilers"][run.CURRENT]["linux-x64"], "sha256", "f" * 64, "compilers"),
                (data["preflight"], "signed_outputs", {}, "preflight"),
                (data["preflight"], "rejections", {}, "preflight"),
                (defaults, "results", {}, "matrix"),
                (signed, "results", defaults["results"], "matrix"),
                (signed, "runs", 200, "runs"),
                (defaults, "random_seed", 0, "shuffle seed"),
                (defaults["pair_order_first_side"][2], 1, "oil/x64", "schedule"),
                (seed["startup"]["samples_ns"], 0, False, "nanoseconds"),
                (seed["finish"], "warmups_ns", [1], "2 durations"),
                (seed["build"], "samples_ns", [1] * 200, "201 durations"),
                (extras["build"]["samples_ns"], 0, -1, "nanoseconds"),
            ]:
                with self.subTest(key=key):
                    old, obj[key] = obj[key], value
                    try:
                        with self.assertRaisesRegex(ValueError, message):
                            check.analyze(data)
                    finally:
                        obj[key] = old

    def test_preflight_rejects_signed_image_change(self):
        case = run.Case("guards", {"main.oil": b"i64"}, b"")
        matrix = {"signed": {key: (key, run.PAIRS["signed"]) for key in run.jobs([case.name])}}
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / case.name).mkdir()

            def build(compiler, directory, case, target):
                image = compiler.parents[2].name.encode()
                (directory / "image").write_bytes(image)
                return 1, image

            with (
                patch.object(run, "prepare", return_value=({case.name: case}, matrix, {"compilers": {}})),
                patch.object(run, "rebuild", return_value={}),
                patch.object(run.language, "runner", return_value=[]),
                patch.object(run.language, "invoke", side_effect=build),
                patch.object(run, "check_elf"),
                patch.object(run.original, "smoke"),
                patch.object(run, "rejection", return_value="unknown type 0"),
                patch.object(run.time, "get_clock_info") as clock,
            ):
                clock.return_value.implementation = "clock_gettime(CLOCK_MONOTONIC)"
                with self.assertRaisesRegex(ValueError, "image changed"):
                    run.collect(work, {}, replay=True)

    def test_rejection_requires_exact_error_and_no_image(self):
        case = run.Case("arithmetic", {"main.oil": b"x: i64"}, b"")
        with tempfile.TemporaryDirectory() as tmp, patch.object(run.subprocess, "run") as command:
            work = Path(tmp)
            (work / case.name).mkdir()
            p = command.return_value
            p.returncode, p.stdout, p.stderr = 2, b"", b"unknown type 3\n"
            self.assertEqual(run.rejection(work, case, "linux-x64"), "unknown type 3")
            p.stderr = b"unknown type 7\n"
            with self.assertRaisesRegex(ValueError, "preflight"):
                run.rejection(work, case, "linux-x64")
            p.stderr = b"unknown type 3\n"
            (work / case.name / "image").touch()
            with self.assertRaisesRegex(ValueError, "preflight"):
                run.rejection(work, case, "linux-x64")


if __name__ == "__main__":
    unittest.main()
