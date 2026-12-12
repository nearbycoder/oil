"""Check stdin fixtures against GNU coreutils. No network or timing needed."""

import subprocess
import unittest

from bench import streams


class Fixtures(unittest.TestCase):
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
