"""Offline tests for the two upstream timing scopes."""

import copy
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


class Evidence(unittest.TestCase):
    def setUp(self):
        self.suite = "modern"
        self.measurements = []
        for key in ["oil", "c"]:
            if key == "oil":
                steps, program = ["./seed build main.oil -o oilbench"], "./oilbench"
            else:
                _, steps, program = study.recipes(self.suite)[key]
            with (
                patch.object(study, "digest", return_value="a" * 64),
                patch.object(study, "timed", side_effect=[123, 22, 21, 20]),
                patch("sys.stderr"),
            ):
                row = study.collect(
                    Path("."), self.suite, [], key, [program], "v", program, 3, 1, steps
                )
            if key == "oil":
                row["source_sha256"] = study.digest(study.HERE / "oil/main.oil")
                row["seed_sha256"] = study.digest(study.ROOT / "bootstrap/seeds/oil-linux-x64")
            self.measurements.append(row)
        missing = [
            {"id": key, "name": study.NAMES[key], "reason": "unavailable"}
            for key in ["blood", *study.recipes(self.suite)]
            if key != "c"
        ]
        with patch.object(
            study,
            "machine",
            return_value={
                "runner": "test",
                "cpu": "CPU",
                "core": 0,
                "runs": 3,
                "warmups": 1,
                "platform": "Linux",
                "timing": "kernel",
            },
        ):
            self.report = study.assemble(self.suite, 0, 3, 1, self.measurements, missing)

    def reject(self, value, *path):
        report = copy.deepcopy(self.report)
        target = report
        for field in path[:-1]:
            target = target[field]
        target[path[-1]] = value
        with self.subTest(path=path), self.assertRaises(ValueError):
            study.validate(report)

    def test_do_not_mix_scopes_or_hide_missing_competitors(self):
        self.reject("process", "environment", "timing")
        self.reject(7656, "workload", "pairs")
        self.reject("new", "source", "commit")
        self.reject("", "excluded", 0, "reason")
        self.reject(self.report["excluded"][1:], "excluded")
        self.reject(self.measurements * 2, "results")
        self.reject(["./fake"], "results", 1, "command")
        self.reject("b" * 64, "results", 0, "source_sha256")

    def test_recompute_statistics_and_reject_bad_observations(self):
        for field, value in [
            ("samples_ms", [1, 2]),
            ("samples_ms", [1, 2, float("nan")]),
            ("warmup_ms", [False]),
            ("samples_ms", [-1, 20, 21]),
            ("median_ms", 23),
            ("min_ms", 2),
            ("max_ms", 99),
            ("checksum", 7),
        ]:
            self.reject(value, "results", 1, field)


if __name__ == "__main__":
    unittest.main()
