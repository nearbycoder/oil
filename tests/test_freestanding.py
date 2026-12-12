"""Freestanding benchmark correctness gates. No network or real timing required."""

import copy
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import freestanding as free
from bench import run


class Inputs(unittest.TestCase):
    def test_selection_uses_original_order_and_arguments(self):
        self.assertEqual(free.cases_for(None), run.CASES)
        selection = free.cases_for(["sum", "count", "names"])
        self.assertEqual(list(selection), ["count", "names", "sum"])
        self.assertEqual(selection["sum"], run.CASES["sum"])
        self.assertEqual({"o" + b[1:] for _, b, *_ in run.CASES.values()}, set(free.SOURCES))
        for names in ([], ["names", "names"], ["unknown"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                free.cases_for(names)

    def test_seed_checked_before_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "source"
            (source / "seeds").mkdir(parents=True)
            (source / "seeds/oil-linux-x64").write_bytes(b"wrong")
            (source / "SHA256SUMS").write_text(f"{run.sha(b'expected')}  seeds/oil-linux-x64\n")
            with patch.object(free, "BOOT", source), patch.object(free.subprocess, "run") as invoke:
                with self.assertRaisesRegex(ValueError, "bootstrap checksum"):
                    free.build_tools(folder / "staging", folder, ["ogrep"])
                invoke.assert_not_called()

    def test_bad_blood_archive_rejected_before_extraction(self):
        pin = {"url": "unused", "size": 3, "sha256": run.sha(b"abc")}
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(run, "PINS", {"bgrep": pin}),
            patch.object(run.subprocess, "check_output", return_value=b"xyz"),
        ):
            with self.assertRaisesRegex(RuntimeError, "archive checksum"):
                run.install_blood(Path(tmp))
            self.assertEqual(list(Path(tmp).iterdir()), [])


class OfflineChecks(unittest.TestCase):
    def setUp(self):
        # Reuse the published workload contracts as fixtures. None of these
        # mock records are written to disk or exposed as benchmark numbers.
        self.reference = json.loads((run.HERE / "results/commands.json").read_text())
        self.study = copy.deepcopy(self.reference)
        self.study["environment"]["suite"] = "freestanding"

    def test_same_references_and_inputs_allow_a_different_oil_image(self):
        self.study["results"]["usage"]["tools"]["oil"]["executable_sha256"] = "0" * 64
        free.compare_reference(self.study, self.reference)

    def test_incompatible_reference(self):
        for field in ("core", "platform", "inputs", "files", "runs", "columns", "warmups"):
            with self.subTest(field=field):
                changed = copy.deepcopy(self.study)
                changed["environment"][field] = None
                with self.assertRaisesRegex(ValueError, field):
                    free.compare_reference(changed, self.reference)

    def test_only_oil_can_change(self):
        for name in ("rg", "bgrep"):
            for field in ("command", "executable_sha256", "executable_bytes"):
                with self.subTest(name=name, field=field):
                    changed = copy.deepcopy(self.study)
                    changed["results"]["count"]["tools"][name][field] = None
                    with self.assertRaisesRegex(ValueError, name):
                        free.compare_reference(changed, self.reference)
        self.study["results"]["count"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "output"):
            free.compare_reference(self.study, self.reference)
        del self.study["results"]["count"]
        with self.assertRaisesRegex(ValueError, "every workload"):
            free.compare_reference(self.study, self.reference)

    def test_record_rejects_wrong_suite_stale_source_or_seed(self):
        with self.assertRaisesRegex(ValueError, "freestanding"):
            free.check_record(self.reference)
        self.study["environment"]["compiler_source_sha256"] = "0" * 64
        for field in ("sources", "compiler_source_sha256", "compiler_sha256"):
            with (
                self.subTest(field=field),
                patch.object(free, "build_tools", return_value={field: "changed"}),
                self.assertRaisesRegex(ValueError, field),
            ):
                free.check_record(self.study)


@unittest.skipUnless(shutil.which("bwrap"), "requires the Linux benchmark sandbox")
class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lab = Path(temp.name)
        self.core = min(os.sched_getaffinity(0))
        (self.lab / "tree").mkdir()
        (self.lab / "source").write_bytes(b"input\n")
        # Exercise the real measurement loop with miniature commands and a
        # deterministic stand-in for the timing child. Staging must be read-only.
        self.program("meter", '"$@" || exit 1\nprintf "1.5 0.5 30\\n" >&2')

    def program(self, name, body):
        path = self.lab / name
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        path.chmod(0o755)

    def stage(self, task, expected):
        (self.lab / f"{task}.expected").write_bytes(expected)
        native, blood, *_ = run.CASES[task]
        for tool in ("o" + blood[1:], native, blood):
            self.program(
                tool,
                'test "$LC_ALL" = C && test "$PWD" = /lab/tree || exit 7\n'
                "if touch /lab/newfile 2>/dev/null; then exit 8; fi\n"
                f"cat /lab/{task}.expected",
            )
        return free.cases_for([task])

    def test_all_three_commands_and_warmup_exclusion(self):
        cases = self.stage("usage", run.allocation_oracle(self.lab / "tree"))
        data = free.measure(self.lab, cases, 3, self.core)
        tools = data["usage"]["tools"]
        self.assertEqual(tools["oil"]["command"], ["/lab/odu", "-skl", "."])
        self.assertEqual(tools["du"]["command"], ["/lab/du", "-skl", "."])
        self.assertEqual(tools["bdu"]["command"], ["/lab/bdu", "-j", "1", "-skl", "."])
        for tool in tools.values():
            self.assertEqual(tool["samples"], [[1.5, 0.5, 30.0]] * 3)
            self.assertEqual(tool["median"], [1.5, 0.5, 30.0])
        self.assertFalse((self.lab / "newfile").exists())

    def test_changed_disk_fixture_rejects_even_unanimous_commands(self):
        expected = run.allocation_oracle(self.lab / "tree")
        wrong = int(expected.split()[0]) + 1
        cases = self.stage("usage", f"{wrong}\t.\n".encode())
        with self.assertRaisesRegex(RuntimeError, "block allocation changed"):
            free.measure(self.lab, cases, 1, self.core)

    def test_mismatch_prevents_timing_for_each_participant(self):
        for tool in ("ogrep", "rg", "bgrep"):
            with self.subTest(tool=tool):
                cases = self.stage("numbered", b"1:fn a\n2:fn b\n")
                self.program(tool, r'printf "2:fn b\n1:fn a\n"')
                self.program("meter", "exit 99")
                with self.assertRaisesRegex(RuntimeError, "parity failed"):
                    free.measure(self.lab, cases, 1, self.core)

    def test_failed_status_rejected_even_if_bytes_match(self):
        cases = self.stage("count", b"2\n")
        self.program("bgrep", "cat /lab/count.expected\nexit 1")
        with self.assertRaisesRegex(RuntimeError, "non-zero exit status 1"):
            free.measure(self.lab, cases, 1, self.core)

    def test_only_listing_order_normalized_and_duplicates_retained(self):
        cases = self.stage("find", b"./a.rs\n./a.rs\n./z.rs\n")
        self.program("ofd", r'printf "./z.rs\n./a.rs\n./a.rs\n"')
        result = free.measure(self.lab, cases, 1, self.core)
        self.assertEqual(result["find"]["tools"]["oil"]["command"][1:], run.CASES["find"][2])
        self.program("ofd", r'printf "./z.rs\n./a.rs\n"')
        with self.assertRaisesRegex(RuntimeError, "parity failed"):
            free.measure(self.lab, cases, 1, self.core)

    def test_data_and_executable_integrity(self):
        cases = self.stage("count", b"1\n")
        data = free.measure(self.lab, cases, 2, self.core)
        for field, invalid in [
            ("command", ["/lab/ogrep", "-c", "wrong"]),
            ("executable_bytes", 0),
            ("executable_sha256", "changed"),
            ("median", [1.5, 1, 30]),
            ("samples", [[1.5, 0.5, 30]]),
            ("samples", [[float("nan"), 0.5, 30], [1.5, 0.5, 30]]),
        ]:
            with self.subTest(field=field, value=invalid):
                changed = copy.deepcopy(data)
                changed["count"]["tools"]["oil"][field] = invalid
                with self.assertRaises(ValueError):
                    free.validate(self.lab, cases, 2, changed)
        with self.assertRaisesRegex(ValueError, "workload selection"):
            free.validate(self.lab, cases, 2, {})
        for field, invalid in [("output_bytes", 0), ("sha256", ""), ("tools", {})]:
            with self.subTest(field=field):
                changed = copy.deepcopy(data)
                changed["count"][field] = invalid
                with self.assertRaises(ValueError):
                    free.validate(self.lab, cases, 2, changed)


if __name__ == "__main__":
    unittest.main()
