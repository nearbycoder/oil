"""Check stdin fixtures against GNU coreutils. No network or timing needed."""

import os
import platform
import subprocess
import tempfile
import unittest
from pathlib import Path

from bench import streams


class Fixtures(unittest.TestCase):
    @unittest.skipUnless((platform.system(), platform.machine()) == ("Linux", "x86_64"),
                         "the timing harness rebuilds the x64 compiler")
    def test_benchmark_uses_distributed_builds_and_exact_pipe_output(self):
        source, expected = streams.fixtures()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            streams.build(root)
            streams.validate_outputs(root, source, expected)
            for name in streams.SOURCES:
                script = streams.freestanding.BOOT / "tools" / name / "build.sh"
                with self.subTest(program=name):
                    x64 = root / (name + "-x64")
                    subprocess.run([script, x64, "linux-x64"], check=True, timeout=30)
                    self.assertEqual(x64.read_bytes(), (root / name).read_bytes())
                    if os.environ.get("QEMU_AARCH64"):
                        arm = root / (name + "-arm64")
                        subprocess.run([script, arm, "linux-arm64"], check=True, timeout=30)
                        for key, (native, flags) in streams.CASES.items():
                            if name == "o" + native:
                                run = subprocess.run(
                                    [os.environ["QEMU_AARCH64"], arm, *flags],
                                    env={**os.environ, **streams.ENV}, input=source,
                                    capture_output=True, check=True, timeout=30,
                                )
                                self.assertEqual(run.stdout, expected[key], key)
                                self.assertEqual(run.stderr, b"", key)

    def test_all_outputs_with_real_pipe(self):
        source, expected = streams.fixtures()
        self.assertEqual(set(streams.CASES), set(expected))
        self.assertGreater(len(source), 1048576)
        self.assertTrue(expected["paste_pairs"].endswith(b"\t\n"))
        for task, (native, flags) in streams.CASES.items():
            with self.subTest(task=task):
                run = subprocess.run(
                    [native, *flags], env={"LC_ALL": "C"}, input=source,
                    capture_output=True, timeout=10, check=True,
                )
                self.assertEqual(run.stderr, b"")
                self.assertEqual(run.stdout, expected[task])


class Timing(unittest.TestCase):
    def test_jobs_are_paired_and_alternate_first_runner(self):
        from collections import Counter

        order = list(streams.schedule(11))
        self.assertEqual(order, list(streams.schedule(11)))
        self.assertEqual(len(order), (11 + streams.WARMUPS) * len(streams.CASES))
        for key, (native, _) in streams.CASES.items():
            jobs = [(i, sides) for i, task, sides in order if task == key]
            self.assertEqual([i for i, _ in jobs], list(range(-2, 11)))
            first = Counter(sides[0] for i, sides in jobs if i >= 0)
            self.assertEqual(set(first), {"oil", native})
            self.assertEqual(sorted(first.values()), [5, 6])
            for (_, a), (_, b) in zip(jobs, jobs[1:]):
                self.assertEqual(a[::-1], b)

    def test_warmups_and_replay_guards(self):
        from copy import deepcopy
        from unittest.mock import patch

        expected = {
            "example": {"sha256": "abc", "tools": {
                side: {"samples": [], "command": [side], "executable_bytes": 90}
                for side in ("oil", "wc")
            }},
        }
        records = deepcopy(expected)
        times = iter([[n, 1, 2] for n in (50, 50, 40, 40, 7, 7, 6, 6, 8, 8)])
        with (
            patch.object(streams, "CASES", {"example": ("wc", [])}),
            patch.object(streams, "invoke", side_effect=times),
        ):
            streams.measure(None, None, records, 3, None)
        saved = {"environment": {"runs": 3}, "results": records}
        streams.verify_samples(saved, expected)
        self.assertEqual(expected["example"]["tools"]["oil"]["samples"], [])
        for field, bad in (("sha256", "wrong"), ("tools", {"oil": {}})):
            with self.subTest(field=field), self.assertRaises(ValueError):
                altered = deepcopy(saved)
                altered["results"]["example"][field] = bad
                streams.verify_samples(altered, expected)
        self.assertEqual(records["example"]["tools"]["oil"]["median"], [7, 1, 2])
        for field, bad in (
            ("command", ["head"]), ("executable_bytes", 2),
            ("median", [6, 1, 2]), ("samples", [[float("nan"), 1, 2]] * 3),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                altered = deepcopy(saved)
                altered["results"]["example"]["tools"]["wc"][field] = bad
                streams.verify_samples(altered, deepcopy(expected))


if __name__ == "__main__":
    unittest.main()
