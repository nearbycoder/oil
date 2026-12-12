"""Offline checks for generated programs and the compiler comparison."""

import copy
import json
import platform
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import run
else:
    import run


class Benchmark(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cases = {case.name: case for case in run.generate()}

    def test_generated_inputs_and_answers(self):
        self.assertEqual(list(self.cases.values()), run.generate())
        expected = {
            "many_functions": (1, 8193, 227248, b"12287\n"),
            "fanout": (1, 2049, 149207, b"2865409024\n"),
            "deep_chain": (1, 2049, 135955, b"12756640576407371743\n"),
            "repeated_files": (33, 2049, 123628, b"196960\n"),
        }
        self.assertEqual(set(self.cases), set(expected))
        for name, case in self.cases.items():
            src = b"\n".join(case.files.values())
            self.assertEqual(
                (len(case.files), src.count(b"fn "), len(src), case.stdout), expected[name]
            )
            self.assertEqual(case.arguments("linux-arm64")[1:-4], list(case.files))

    def test_order_reverses_only_whole_functions_and_paths(self):
        for original in self.cases.values():
            changed = original.with_reverse_order().forward
            self.assertEqual(list(changed.files), list(reversed(original.files)))
            self.assertEqual(changed.stdout, original.stdout)
            for path, data in original.files.items():
                self.assertEqual(
                    changed.files[path], b"".join(reversed(data.splitlines(keepends=True)))
                )
            self.assertTrue(next(iter(changed.files.values())).startswith(b"fn main()"))
            self.assertEqual(changed.with_reverse_order().forward.files, original.files)

    def test_pinned_seed_must_match_manifest(self):
        with (
            patch.object(run, "baseline", side_effect=[b"wrong", b"bad  seeds/oil-linux-x64\n"]),
            self.assertRaisesRegex(ValueError, "checksum"),
        ):
            run.compiler(self.work, "linux-x64", "before", None)
        self.assertFalse((self.work / "before").exists())

    def test_one_of_each_job_and_warmup_exclusion(self):
        schedule = run.schedule(self.cases, 3)
        self.assertEqual(schedule, run.schedule(self.cases, 3))
        self.assertNotEqual(schedule[0], schedule[1])
        for order in schedule:
            self.assertEqual(len(set(order)), 16)
            self.assertCountEqual(order, schedule[0])
        summary = run.summary([999999999, 3000000, 1000000], b"image", 2, 1)
        self.assertEqual(summary["median_ms"], 2)
        self.assertEqual(summary["warmup_ns"], [999999999])
        for invalid in ([], [0], [False], [-1], [1.5]):
            with self.assertRaises(ValueError):
                run.summary(invalid, b"image", 1, 0)

    def test_wrong_architecture_status_or_output_stops_run(self):
        case = self.cases["fanout"]
        image = b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00"
        with patch.object(subprocess, "run") as execute:
            with self.assertRaisesRegex(ValueError, "linux-arm64"):
                run.execute(self.work, [], "linux-arm64", case, image)
            execute.assert_not_called()
            for status, out, err in [
                (2, case.stdout, b""),
                (0, case.stdout[:-1], b""),
                (0, case.stdout, b"!"),
            ]:
                execute.return_value = subprocess.CompletedProcess([], status, out, err)
                with self.assertRaisesRegex(ValueError, "expected"):
                    run.execute(self.work, [], "linux-x64", case, image)

    def test_late_byte_difference_fails_even_when_size_matches(self):
        (self.work / "fanout").mkdir()
        (self.work / "fanout/image").touch()
        job = "fanout/linux-x64/before"
        with (
            patch.object(run, "invoke", side_effect=[(42, b"a"), (43, b"b")]),
            patch.object(run, "execute") as execute,
            self.assertRaisesRegex(ValueError, "non-deterministic"),
        ):
            run.builds(self.work, self.cases, {"linux-x64": []}, [[job], [job]])
        execute.assert_called_once()

    def test_offline_replay_checks_schedule_inputs_statistics_and_images(self):
        env = {"host": "linux-x64", "core": 1, "cpu": "cpu", "platform": "platform", "python": "3"}
        jobs = run.schedule(self.cases, 1)[0]
        images = {job: job.encode() for job in jobs}
        samples = {job: [100, 200] for job in jobs}
        report = run.report(self.cases, {}, env, samples, images, 1, 1)
        with patch.object(run, "builds", return_value=({}, images)) as replay:
            run.verify(self.work, self.cases, {}, {}, report, env["host"])
            for path, value in [
                (("order", 0), ["arbitrary-command"]),
                (("results", 0, "args"), ["arbitrary-command"]),
                (("results", 0, "stdout"), ""),
                (("results", 1, "input_bytes"), 0),
                (("results", 2, "before", "median_ms"), 9),
                (("results", 3, "after", "samples_ns"), []),
                (("results", 4, "after", "output_sha256"), "other"),
                (("results", 5, "bytes_delta"), False),
                (("results", 6, "speedup"), 2),
            ]:
                forged = copy.deepcopy(report)
                owner = forged
                for key in path[:-1]:
                    owner = owner[key]
                owner[path[-1]] = value
                with self.subTest(path=path), self.assertRaises(ValueError):
                    run.verify(self.work, self.cases, {}, {}, forged, env["host"])
                self.assertEqual(replay.call_args.args[-1], [jobs])

    @unittest.skipUnless(platform.system() == "Linux" and run.HOST, "requires Linux x64 or ARM64")
    def test_local_seed(self):
        run.compiler(self.work, run.HOST, "after", None)
        run.prepare(self.work, self.cases)
        jobs = [f"{name}/{run.HOST}/after" for name in self.cases]
        run.builds(self.work, self.cases, {run.HOST: []}, [jobs])

    @unittest.skipUnless(platform.system() == "Linux" and run.HOST, "requires Linux x64 or ARM64")
    def test_cli_both_targets_when_emulator_available(self):
        foreign = next(target for target in run.MACHINES if target != run.HOST)
        try:
            run.runner(foreign, run.HOST)
        except ValueError as exc:
            self.skipTest(str(exc))
        # Use the local seed on both sides so a shallow checkout suffices.
        seed = run.ROOT / "bootstrap/seeds" / f"oil-{run.HOST}"
        command = [sys.executable, "-B", run.__file__, "--before", seed]
        saved = self.work / "report.json"
        saved.write_bytes(
            subprocess.check_output([*command, "--runs", "1", "--warmups", "0"], timeout=60)
        )
        report = json.loads(saved.read_bytes())
        self.assertEqual(len(report["results"]), 8)
        for row in report["results"]:
            self.assertEqual(row["before"]["output_sha256"], row["after"]["output_sha256"])
        subprocess.run([*command, "--check", saved], timeout=60, check=True)

        command.append("--callers-first")
        forward = json.loads(subprocess.check_output(
            [*command, "--runs", "1", "--warmups", "0"], timeout=60
        ))
        self.assertEqual(forward["schema"], "oil.language.v1")
        for old, row in zip(report["results"], forward["results"], strict=True):
            self.assertEqual((old["id"], old["target"]), (row["id"], row["target"]))
            self.assertNotEqual(old["input_sha256"], row["input_sha256"])
            self.assertEqual(row["before"]["output_sha256"], row["after"]["output_sha256"])
        saved.write_text(json.dumps(forward))
        subprocess.run([*command, "--check", saved], timeout=60, check=True)
        command = [sys.executable, "-B", run.__file__, "--compare-order"]
        saved.write_bytes(
            subprocess.check_output([*command, "--runs", "1", "--warmups", "0"], timeout=60)
        )
        report = json.loads(saved.read_bytes())
        self.assertEqual(report["schema"], "oil.order.v1")
        self.assertEqual(report["compilers"]["before"], report["compilers"]["after"])
        for row in report["results"]:
            self.assertNotEqual(row["input_sha256"], row["forward_input_sha256"])
            if row["files"] > 1:
                self.assertEqual(row["forward_args"][1], "main.oil")
                self.assertNotEqual(row["args"], row["forward_args"])
        subprocess.run([*command, "--check", saved], timeout=60, check=True)
        report["results"][0]["forward_input_sha256"] = "wrong"
        saved.write_text(json.dumps(report))
        failed = subprocess.run([*command, "--check", saved], timeout=60, capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn(b"report differs", failed.stderr)


if __name__ == "__main__":
    unittest.main()
