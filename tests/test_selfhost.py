"""Correctness gates for the pinned self-hosted compiler comparison."""

import copy
import json
import os
import platform
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import selfhost as lab


class Benchmark(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def snapshot(self, dest, revision, paths):
        # Each side deliberately has a different seed and matching manifest.
        manifest = []
        for target in [lab.X64, lab.ARM]:
            name = f"seeds/oil-{target}"
            data = (target + revision).encode()
            self.write(dest / "bootstrap" / name, data)
            manifest.append(f"{lab.sha(data)}  {name}")
        self.write(dest / "bootstrap/SHA256SUMS", "\n".join(manifest).encode())
        for path in paths:
            if path.endswith(".oil"):
                self.write(dest / path, path.encode())

    @staticmethod
    def write(file, data):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)

    def test_inputs_are_only_from_new_revision(self):
        with patch.object(lab, "archive", side_effect=self.snapshot):
            compilers = lab.prepare(self.work)
        self.assertNotEqual(compilers["before"]["sha256"], compilers["after"]["sha256"])
        self.assertFalse((self.work / "before/bootstrap/oil.oil").exists())
        self.assertTrue((self.work / "after/bootstrap/oil.oil").is_file())
        self.assertEqual(
            lab.arguments("compiler_arm64"),
            ["build", "bootstrap/oil.oil", "-o", "image", "--target", lab.ARM],
        )

    def test_corrupt_seeds_never_execute(self):
        def corrupt(dest, revision, paths):
            self.snapshot(dest, revision, paths)
            if dest.name == side:
                (dest / "bootstrap/seeds" / f"oil-{target}").write_bytes(b"tampered")

        for side in lab.REVISIONS:
            for target in (lab.X64, lab.ARM):
                with (
                    self.subTest(side=side, target=target),
                    patch.object(lab, "archive", side_effect=corrupt),
                    patch.object(lab, "invoke") as invoke,
                ):
                    with self.assertRaisesRegex(ValueError, "checksum"):
                        lab.measure(self.work, 19)
                    invoke.assert_not_called()

    def test_every_round_has_one_of_each_job(self):
        rounds = lab.schedule()
        self.assertEqual(rounds, lab.schedule())
        self.assertEqual(len(rounds), 33)
        self.assertNotEqual(rounds[0], rounds[1])
        for order in rounds:
            self.assertCountEqual(order, lab.JOBS)
            self.assertEqual(len(order), 8)

    def test_matching_each_other_is_insufficient_for_self_compilation(self):
        with patch.object(lab, "archive", side_effect=self.snapshot):
            lab.prepare(self.work)
        for case in ("compiler_x64", "compiler_arm64"):
            with (
                patch.object(lab, "invoke", return_value=(1, b"wrong seed")),
                self.assertRaisesRegex(ValueError, case),
            ):
                lab.builds(self.work, [[f"{case}/before", f"{case}/after"]])

    def test_late_byte_difference_in_either_program_stops_the_run(self):
        with patch.object(lab, "archive", side_effect=self.snapshot):
            lab.prepare(self.work)
        for case in ("smoke", "levenshtein"):
            outputs = [(1, b"original")] * 4 + [(1, b"originaL")]
            with (
                patch.object(lab, "invoke", side_effect=outputs),
                self.assertRaisesRegex(ValueError, case),
            ):
                lab.builds(self.work, [[f"{case}/before", f"{case}/after"]] * 3)

    def test_restore_affinity_on_failure(self):
        with (
            patch.object(lab, "prepare"),
            patch.object(os, "sched_getaffinity", return_value={1, 4}, create=True),
            patch.object(os, "sched_setaffinity", create=True) as pin,
            patch.object(lab, "builds", side_effect=RuntimeError),
        ):
            with self.assertRaises(ValueError):
                lab.measure(self.work, 9)
            pin.assert_not_called()
            with self.assertRaises(RuntimeError):
                lab.measure(self.work, 4)
            self.assertEqual([call.args[1] for call in pin.call_args_list], [{4}, {1, 4}])

    def test_warmups_are_recorded_outside_the_distribution(self):
        values = [500, 900, *range(1, 32)]
        result = lab.summary(values)
        self.assertEqual(result["warmup_ms"], [500, 900])
        self.assertEqual((result["min_ms"], result["median_ms"], result["max_ms"]), (1, 16, 31))
        for invalid in (False, 0, -3, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                lab.summary([invalid, *values[1:]])
        with self.assertRaises(ValueError):
            lab.summary(values[:-1])

    def test_forged_reports_are_rejected(self):
        with patch.object(lab, "archive", side_effect=self.snapshot):
            compilers = lab.prepare(self.work)
        _, images = lab.builds(self.work, [])
        images.update(smoke=b"abc", levenshtein=b"xyz")
        saved = lab.report(
            self.work,
            {"core": 1, "cpu": "cpu", "platform": "host", "python": "3"},
            compilers,
            {job: [1] * 33 for job in lab.JOBS},
            images,
        )
        with (
            patch.object(lab, "prepare", return_value=compilers),
            patch.object(lab, "builds", return_value=({}, images)),
        ):
            lab.verify(self.work, saved)
            for path, value in [
                (("order", 0), []),
                (("source_revision",), "HEAD"),
                (("compilers", "before", "sha256"), "0" * 64),
                (("results", 1, "output_sha256"), "f" * 64),
                (("results", 2, "target"), lab.ARM),
                (("results", 0, "before", "median_ms"), 3),
                (("results", 0, "after", "samples_ms"), [1] * 30),
                (("results", 0, "speedup"), True),
                (("results", 3, "input_bytes"), 0),
            ]:
                altered = copy.deepcopy(saved)
                owner = altered
                for key in path[:-1]:
                    owner = owner[key]
                owner[path[-1]] = value
                with self.subTest(path=path), self.assertRaises(ValueError):
                    lab.verify(self.work, altered)

    @unittest.skipUnless(
        (platform.system(), platform.machine()) == ("Linux", "x86_64") and shutil.which("git"),
        "requires Linux x64 and Git",
    )
    def test_frozen_report_replays_real_builds(self):
        for revision in lab.REVISIONS.values():
            if subprocess.run(
                ["git", "--no-replace-objects", "-C", lab.ROOT, "cat-file", "-e", revision],
                env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
                check=False,
            ).returncode:
                self.skipTest("pinned history is unavailable in this checkout")
        saved = json.loads((lab.ROOT / "bench/results/selfhost.json").read_text())
        lab.verify(self.work, saved)


if __name__ == "__main__":
    unittest.main()
