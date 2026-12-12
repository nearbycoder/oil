"""Recompute the published results without executing any Oil programs."""

import json
import tempfile
import unittest
from pathlib import Path
from statistics import median
from unittest.mock import patch

from . import check, run


class Study(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(check.SAVED.read_bytes(), object_pairs_hook=check.compare.unique_keys)

    def test_all_paired_intervals_and_tables(self):
        self.assertEqual(len(self.data["results"]), 3 * 34)
        self.check_tables(self.data, "results.md", 22, 38)
        repeat = json.loads(check.SAVED.with_name("records.json").read_bytes(),
                            object_pairs_hook=check.compare.unique_keys)
        self.assertEqual(len(repeat["results"]), 3 * 2)
        self.check_tables(repeat, "records.md", 86, 114)

    def check_tables(self, data, name, low, high):
        stats = check.analyze(data)
        for key, samples in data["results"].items():
            pair, job = key.split("/", 1)
            for metric, row in stats["results"][pair][job].items():
                if metric == "probe_total":
                    old, new = ([sum(samples[s][k]["samples_ns"][i] for k in run.PHASES)
                                 for i in range(data["runs"])] for s in ("before", "after"))
                else:
                    old, new = (samples[s][metric]["samples_ns"] for s in ("before", "after"))
                deltas = [a - b for b, a in zip(old, new, strict=True)]
                pct = sorted(100 * d / b for d, b in zip(deltas, old, strict=True))
                ms = sorted(d / 1e6 for d in deltas)
                self.assertEqual(row["paired_median_pct"], median(pct))
                self.assertEqual(row["interval_95_pct"], [pct[low], pct[high]])
                self.assertEqual(row["paired_median_ms"], median(ms))
                self.assertEqual(row["interval_95_ms"], [ms[low], ms[high]])
                self.assertEqual(row["wins"], sum(v < 0 for v in deltas))
                self.assertEqual(row["status"] == "regression", pct[low] > 5)
        self.assertEqual(check.markdown(data, stats), check.SAVED.with_name(name).read_text())

    def test_scope_and_regressions(self):
        stats = check.analyze(self.data)
        self.assertEqual(len(stats["original"]["regression"]), 9)
        self.assertEqual(stats["original"]["losses"], 2017)
        control, old, recent = "048f3c5-1e0e261", "048f3c5-1462112", "1e0e261-1462112"
        self.assertEqual(len(stats["builds"][control]["regression"]), 5)
        for pair, wins, faster in [(old, 1908, 32), (recent, 2002, 34)]:
            summary = stats["builds"][pair]
            self.assertEqual(summary["wins"], wins)
            self.assertEqual(len(summary["faster"]), faster)
            self.assertEqual(summary["regression"], [])
            self.assertEqual(summary["includes_margin"], [])
            rows = stats["results"][pair]
            self.assertTrue(all(m["startup"]["status"] == "inconclusive" for m in rows.values()))
            self.assertTrue(all(m["read"]["status"] == "faster" for m in rows.values()))
        self.assertEqual(stats["builds"][old]["slower"], ["records/linux-x64"])
        self.assertEqual(stats["builds"][old]["inconclusive"], ["records/linux-arm64"])
        self.assertEqual({k for k, m in stats["results"][old].items()
                          if m["declarations"]["status"] == "regression"},
                         {"records/linux-x64", "records/linux-arm64"})

    def test_records_summary(self):
        repeat = json.loads(check.SAVED.with_name("records.json").read_bytes(),
                            object_pairs_hook=check.compare.unique_keys)
        full, focused = (check.analyze(d)["results"] for d in (self.data, repeat))
        old, recent = "048f3c5-1462112", "1e0e261-1462112"
        readme = check.SAVED.with_name("README.md").read_text()
        for target in ("x64", "ARM64"):
            key = "records/linux-" + target.lower()
            builds = [check.change(rows[pair][key]["build"], pct=True)
                      for pair in (old, recent) for rows in (full, focused)]
            probes = [check.change(rows[old][key]["declarations"], pct=True)
                      for rows in (full, focused)]
            probes.extend(check.change(focused[old][key][phase]) for phase in ("read", "startup"))
            for cells in (builds, probes):
                self.assertIn(f"| {target} | " + " | ".join(cells) + " |", readme)
            self.assertEqual(focused[old][key]["build"]["status"], "slower")
            self.assertEqual(focused[old][key]["declarations"]["status"], "regression")
            self.assertEqual(focused[recent][key]["build"]["status"], "faster")

    def test_preflight_rejects_probe_image_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            cases = {"records": run.original.records()}
            image = b"reference"
            metadata = {"outputs": {"records/linux-x64": run.original.identity(image)}}
            (work / "records").mkdir()
            (work / "records/image").write_bytes(image)
            with (
                patch.object(run, "prepare", return_value=(cases, metadata)),
                patch.object(run, "build_probes", return_value={}),
                patch.object(run.language, "runner", return_value=[]),
                patch.object(run.language, "invoke", return_value=(100, image)),
                patch.object(run, "profile", return_value=({}, image + b"x")),
                patch.object(run, "check_elf"),
                patch.object(run.original, "smoke"),
                patch.object(run.time, "get_clock_info") as clock,
            ):
                clock.return_value.implementation = "clock_gettime(CLOCK_MONOTONIC)"
                with self.assertRaisesRegex(ValueError, "image changed"):
                    run.collect(work, {}, replay=True)

    def test_invalid_evidence(self):
        data = self.data
        first = next(iter(data["results"].values()))["before"]
        for obj, key, value, message in [
            (data, "failures", ["changed image"], "failed study"),
            (data, "schema", run.REPEAT, "run count"),
            (data, "original_sha256", "f" * 64, "original_sha256"),
            (data["environment"], "affinity", [6, 22], "affinity"),
            (data["pair_order_first_side"][0], 0, "other/after", "schedule"),
            (data["inputs"]["ojq"], "files", [], "inputs"),
            (data["compilers"][run.CURRENT]["source"], "bytes", 1, "compilers"),
            (data["compilers"][run.CURRENT]["linux-x64"], "sha256", "a" * 64, "compilers"),
            (data["outputs"]["records/linux-arm64"], "bytes", 1, "outputs"),
            (first["build"], "samples_ns", [1] * 60, "61 durations"),
            (first["startup"]["warmups_ns"], 0, True, "nanoseconds"),
            (first["declarations"]["samples_ns"], 0, -1, "nanoseconds"),
            (data, "results", {}, "matrix"),
        ]:
            with self.subTest(field=key):
                old, obj[key] = obj[key], value
                try:
                    with self.assertRaisesRegex(ValueError, message):
                        check.analyze(data)
                finally:
                    obj[key] = old

    def test_probe_boundaries(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(run.subprocess, "run") as command,
            patch.object(run.time, "perf_counter_ns", side_effect=[100, 250] * 3),
        ):
            directory = Path(tmp)
            (directory / "image").write_bytes(b"ELF")
            (directory / "image").chmod(0o700)
            proc = command.return_value
            proc.returncode, proc.stderr = 0, b""
            proc.stdout = b"110\n130\n160\n200\n"
            args = ("probe", directory, run.original.records(), "linux-x64")
            values, image = run.profile(*args)
            self.assertEqual(image, b"ELF")
            self.assertEqual(values, {"startup": 10, "read": 20, "lex": 30, "declarations": 40, "finish": 50})
            for invalid in (b"110\n130\n", b"110\n130\n120\n200\n"):
                proc.stdout = invalid
                with self.assertRaises(ValueError):
                    run.profile(*args)


if __name__ == "__main__":
    unittest.main()
