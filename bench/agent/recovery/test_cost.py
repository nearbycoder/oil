"""Exercise the paired runner and analysis with synthetic clocks, without executing Oil."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import check, run

SMOKE = "3f0246f0223bcce8ee809bfb0126473e4d7097ea"


class Recovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            _, cls.metadata = run.prepare(Path(tmp), SMOKE)

    def report(self, runs):
        meta = self.metadata
        env = {k: "test" for k in ("cpu", "platform", "python", "siblings", "filesystem", "qemu")}
        env.update(utc_start="2020-01-01T00:00:00+00:00", core=6, affinity=[6])
        report = {"environment": env, "failures": []}
        calls = []

        def invoke(rev, job, mode):
            calls.append((rev, job, mode))
            if mode == "build":
                return {"build": 100 if rev != SMOKE else 105}
            return {k: 12 if rev != SMOKE else 10 for k in run.integrated.PHASES}

        def preflight(work, candidate, result):
            result.update(meta, probes={rev: run.original.identity(b"mock") for rev in meta["compilers"]})
            return invoke

        with patch.object(run, "preflight", preflight):
            run.collect(None, SMOKE, runs, report)
        expected = []
        jobs = run.matrix(meta)
        for row in report["pair_order_first_side"]:
            for entry in row:
                key, first = entry.rsplit("/", 1)
                revisions, job = jobs[key]
                expected.extend((rev, job) for rev in (revisions if first == "before" else revisions[::-1]))
        self.assertEqual(calls, [(rev, job, mode) for mode in ("build", "probe") for rev, job in expected])
        report["content_sha256"] = run.digest(report)
        return report

    def test_fixed_inputs(self):
        self.assertEqual(len(run.matrix(self.metadata)), 68)
        self.assertEqual(len(self.metadata["outputs"]), 34)
        self.assertEqual(self.metadata["pairs"], {b[:8]: [b, SMOKE] for b in run.BASELINES})
        # The rehearsal commit has the same Linux compiler as the later baseline.
        for key in ("source", "probe_source", *run.compare.TARGETS):
            self.assertEqual(self.metadata["compilers"][SMOKE][key],
                             self.metadata["compilers"][run.signed.CURRENT][key])

    def test_smoke_and_trust(self):
        report = self.report(0)
        result = check.analyze(report, SMOKE)
        self.assertTrue(result["smoke"])
        self.assertNotIn("results", result)
        with self.assertRaisesRegex(ValueError, "only warmups"):
            check.markdown(report, result)
        with self.assertRaisesRegex(ValueError, "explicit trusted"):
            check.analyze(report, replay=True)
        with self.assertRaisesRegex(ValueError, "unexpected candidate"):
            check.analyze(report, run.signed.CURRENT, replay=True)
        with self.assertRaisesRegex(ValueError, "invalid digest"):
            run.verify_commit("HEAD")

    def test_pairs_and_margins(self):
        for n, low, high in ((61, 22, 38), (201, 86, 114)):
            report = self.report(n)
            # Reverse ordered changes, so taking the endpoints in schedule order fails.
            key = "1462112e/records/linux-x64"
            row = report["results"][key]
            row["after"]["build"]["samples_ns"] = list(range(100 + n - 1, 99, -1))
            report["content_sha256"] = run.digest(report)
            stats = check.analyze(report)
            self.assertEqual(stats["builds"]["1462112e"]["regression"], ["records/linux-x64"])
            self.assertEqual(len(stats["builds"]["15cafea7"]["slower"]), 34)
            metrics = stats["results"]["1462112e"]["records/linux-x64"]
            build = metrics["build"]
            self.assertEqual(build["interval_95_pct"], [low, high])
            self.assertEqual(build["interval_95_ms"], [low / 1e6, high / 1e6])
            self.assertEqual(build["paired_median_pct"], n // 2)
            self.assertEqual(build["ties"], 1)
            self.assertEqual(metrics["probe_total"]["paired_median_ms"], -10 / 1e6)
            self.assertEqual(metrics["probe_total"]["wins"], n)
            self.assertEqual(check.markdown(report, stats).count("| `records/linux-x64` |"), 4)

    def test_original_summary_parity(self):
        # Exercise nonuniform timings and order splits on all 34 jobs.
        raw = json.loads(check.integrated.SAVED.read_bytes(), object_pairs_hook=run.compare.unique_keys)
        rows = check.integrated.analyze(raw)["results"]["1e0e261-1462112"]
        orders = [dict(entry.rsplit("/", 1) for entry in row)
                  for row in raw["pair_order_first_side"][raw["warmups"]:]]
        self.assertEqual(self.metadata["outputs"], raw["outputs"])
        for job, expected in rows.items():
            key = f"1e0e261-1462112/{job}"
            actual = check.paired(raw["results"][key], [order[key] for order in orders])
            self.assertEqual(actual, expected)

    def test_reject_drift(self):
        report = self.report(0)
        key = next(iter(report["results"]))
        samples = report["results"][key]["before"]["build"]["warmups_ns"]
        samples[0] += 1
        with self.assertRaisesRegex(ValueError, "checksum"):
            check.analyze(report)
        for obj, name, value, reason in [
            (report, "failures", ["wrong image"], "failed"),
            (report["environment"], "affinity", [6, 22], "affinity"),
            (report, "runs", 61, "parameters"),
            (report, "pairs", {}, "pairs"),
            (report, "inputs", {}, "inputs"),
            (report, "compilers", {}, "compilers"),
            (report, "outputs", {}, "outputs"),
            (report, "probes", {}, "probes"),
            (report, "results", {}, "matrix"),
            (report["pair_order_first_side"][0], 0, "other/before", "schedule"),
            (samples, 0, True, "nanoseconds"),
        ]:
            with self.subTest(name=name):
                old = obj[name]
                obj[name] = value
                try:
                    report["content_sha256"] = run.digest(report)
                    with self.assertRaisesRegex(ValueError, reason):
                        check.analyze(report)
                finally:
                    obj[name] = old
        with self.assertRaisesRegex(ValueError, "duplicate"):
            json.loads('{"runs": 61, "runs": 201}', object_pairs_hook=run.compare.unique_keys)

    def test_changed_probe_blocks_timing(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "records").mkdir()
            (work / "records/image").write_bytes(b"reference")
            cases = {"records": run.original.records()}
            meta = {"outputs": {"records/linux-x64": run.original.identity(b"reference")},
                    "compilers": {SMOKE: {}}}
            with (
                patch.object(run, "prepare", return_value=(cases, meta)),
                patch.object(run.signed, "rebuild", return_value={}),
                patch.object(run.language, "runner", return_value=[]),
                patch.object(run.language, "invoke", return_value=(100, b"reference")),
                patch.object(run.integrated, "profile", return_value=({}, b"different")),
                patch.object(run, "check_elf"),
                patch.object(run.original, "smoke"),
                patch.object(run.integrated, "schedule") as schedule,
                patch.object(run.time, "get_clock_info") as clock,
            ):
                clock.return_value.implementation = "clock_gettime(CLOCK_MONOTONIC)"
                with self.assertRaisesRegex(ValueError, "image changed"):
                    run.collect(work, SMOKE, 0, {})
                schedule.assert_not_called()


if __name__ == "__main__":
    unittest.main()
