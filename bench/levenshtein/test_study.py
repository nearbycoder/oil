"""Offline tests for the two upstream timing scopes."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import study
else:
    import study


class Correctness(unittest.TestCase):
    def test_original_measurements_are_preserved(self):
        for name, expected in [
            ("results.json", "ba5783fb3c3af45c16911242d245b6160dbc1a4bca75d6c9f1cc9b113d28477e"),
            ("modern.json", "bcf4daf6c672f0d6269d145115f99ad04cd7240a369dc7736b3b2853ebb94d87"),
        ]:
            path = study.HERE / "history" / name
            self.assertEqual(study.digest(path), expected)
            with self.assertRaisesRegex(ValueError, "invalid oil metadata"):
                study.validate(json.loads(path.read_text()))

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
                row["version"] = f"Oil linux-x64 seed {row['seed_sha256'][:12]}"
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

    def test_current_algorithm_requires_matching_oil_source_and_seed(self):
        archived = json.loads((study.HERE / "history/modern.json").read_text())
        prior = next(row for row in archived["results"] if row["id"] == "oil")
        self.assertIn("32 packed two-bit", self.measurements[0]["algorithm"])
        self.assertIn("horizontal and vertical differences", self.measurements[0]["algorithm"])
        for field in ("algorithm", "source_sha256", "seed_sha256", "version"):
            self.reject(prior[field], "results", 0, field)

    def test_local_revision_is_explicit_offline_and_never_falls_back(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(study.subprocess, "check_output") as git,
        ):
            work = Path(tmp)
            self.assertEqual(study.study_inputs(work, None), study.HERE)
            for bad in ["HEAD", "branch:seed", "--help", "x" * 40, "1234"]:
                with self.assertRaises(ValueError):
                    study.study_inputs(work, bad)
            git.assert_not_called()
            git.return_value = "f" * 40
            with self.assertRaisesRegex(ValueError, "own hash"):
                study.study_inputs(work, "a" * 7)

            def pinned(command, env, **kwargs):
                self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
                self.assertIn("--no-replace-objects", command)
                if "rev-parse" in command:
                    return "a" * 40
                self.assertIn("cat-file", command)
                commit, path = command[-1].split(":")
                self.assertEqual(commit, "a" * 40)
                return (study.ROOT / path).read_bytes()

            git.side_effect = pinned
            inputs = study.study_inputs(work, "a" * 7)
            self.assertFalse((inputs / "study.py").exists())
            study.validate(self.report, inputs)

            seed = inputs.parents[1] / "bootstrap/seeds/oil-linux-x64"
            seed.write_bytes(b"changed despite an unchanged manifest")
            with self.assertRaisesRegex(ValueError, "seed SHA-256"):
                study.validate(self.report, inputs)
            with self.assertRaisesRegex(ValueError, "seed SHA-256"):
                study.oil_image(work, inputs)
            study.validate(self.report)

            (inputs / "kernel.go.inc").write_text("unrecorded adapter")
            with self.assertRaisesRegex(ValueError, "harness inputs"):
                study.validate(self.report, inputs)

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
