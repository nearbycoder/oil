"""Offline tests for the two upstream timing scopes."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import study
else:
    import study


class Correctness(unittest.TestCase):
    def test_fixture_identity_and_shape(self):
        self.assertEqual(study.workload("legacy")["pairs"], 88 * 87)
        self.assertEqual(study.workload("modern")["pairs"], 72 * 71 // 2)
        with tempfile.TemporaryDirectory() as temp:
            for suite in study.INPUTS:
                (Path(temp) / study.workload(suite)["input"]).write_text("kitten\nsitting")
                with self.assertRaisesRegex(ValueError, "hash"):
                    study.read_input(Path(temp), suite)

    def test_legacy_requires_exact_process_output(self):
        text = b"times: 7656\nmin_distance: 7\n"
        with patch.object(study, "execute", return_value=(text, 15)) as execute:
            self.assertEqual(study.timed(["tool"], ".", "legacy", ["a", "b"], "oil"), 15)
            self.assertEqual(execute.call_args.args[0], ["tool", "a", "b"])
            for invalid in (
                text.replace(b"7656", b"2556"),
                text[:-1],
                text.replace(b": 7\n", b": 8\n"),
            ):
                execute.return_value = (invalid, 15)
                with self.assertRaises(ValueError):
                    study.timed(["tool"], ".", "legacy", [], "oil")

    def test_single_kernel_observation_and_sum(self):
        with patch.object(study, "execute", return_value=(b"554324 12000000\n", 120)) as execute:
            self.assertEqual(study.timed(["tool"], ".", "modern", [], "oil"), 12)
            self.assertEqual(execute.call_args.args[0], ["tool", "levenshtein-words.txt"])
            execute.return_value = (b"12.5,0,12.5,12.5,1,554324\n", 120)
            self.assertEqual(study.timed(["tool"], ".", "modern", [], "c"), 12.5)
            self.assertEqual(execute.call_args.args[0], ["tool", "1", "0", "levenshtein-words.txt"])
            for bad in (
                b"1,0,1,1,1,0",
                b"1,0,1,1,2,554324",
                b"1,1,1,1,1,554324",
                b"0,0,0,0,1,554324",
            ):
                execute.return_value = (bad, 120)
                with self.assertRaises(ValueError):
                    study.timed(["tool"], ".", "modern", [], "c")

    def test_warmups_excluded_from_median_but_must_pass(self):
        def collect():
            return study.collect(
                Path("."), "legacy", [], "c", ["./c/code"], "v", "c/code", 3, 2, []
            )

        with (
            patch.object(study, "execute", return_value=(b"times: 6\nmin_distance: 3\n", 1)),
            patch.object(study, "digest", return_value="a" * 64),
            patch.object(study, "timed", side_effect=[999, 998, 2, 4, 3]) as timed,
        ):
            record = collect()
            self.assertEqual(record["warmup_ms"], [999, 998])
            self.assertEqual(record["median_ms"], 3)
            timed.side_effect = ValueError("warmup failed")
            with self.assertRaisesRegex(ValueError, "warmup"):
                collect()


if __name__ == "__main__":
    unittest.main()
