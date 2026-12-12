"""Tests for the freestanding command conformance runner."""

import copy
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bench import standalone_parity as parity
from bench.standalone_parity import Capture, Case


def case(**values):
    return Case("ogrep-files", {"name": "search", "args": [], "status": 0, **values})


class Selection(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "ogrep-files.json"
        self.path.write_text(json.dumps([case(name="Zulu").spec, case(name="Alpha").spec]))
        (self.root / "oawk-records.json").write_text(json.dumps([case().spec]))

    def test_order_filters_and_exclusions(self):
        all_cases, groups = parity.select(suite=self.root)
        self.assertEqual([c.spec["name"] for c in all_cases], ["search", "Zulu", "Alpha"])
        subset, meta = parity.select(["ogrep"], "aLPHa", self.root)
        self.assertEqual(subset, all_cases[2:])
        self.assertEqual(meta["oawk-records"]["selected"], 0)
        self.assertEqual(meta["ogrep-files"]["available"], 2)
        self.assertEqual(meta["ogrep-files"]["selected"], 1)
        self.assertEqual(groups["ogrep-files"]["cases_sha256"], parity.sha(self.path.read_bytes()))
        for only, pattern in [(["unknown"], ""), (["ogrep"] * 2, ""), ([], "missing")]:
            with self.assertRaises(ValueError):
                parity.select(only, pattern, self.root)

    def test_malformed_fixtures_never_disappear(self):
        for bad in [case().spec, case(args=[3]).spec, case(status=True).spec, case(sort="no").spec]:
            self.path.write_text(json.dumps([bad, case().spec]))
            with self.assertRaises(ValueError):
                parity.select(["oawk"], suite=self.root)
        for malformed in [
            "[null]",
            '[{"name":"original","name":"duplicate","args":[],"status":0}]',
        ]:
            self.path.write_text(malformed)
            with self.assertRaises(ValueError):
                parity.select(suite=self.root)


class ExactResults(unittest.TestCase):
    def test_sorting_is_opt_in_and_preserves_multiplicity_and_final_record(self):
        for order, delim in [("lines", b"\n"), ("nul", b"\0")]:
            a = Capture(0, delim.join([b"a", b"b", b"a", b""]))
            b = Capture(0, delim.join([b"a", b"a", b"b", b""]))
            self.assertEqual(parity.compare(case(), a, b)["result"], "different")
            self.assertEqual(parity.compare(case(sort=order), a, b)["result"], "match")
            for invalid in (b.stdout[:-1], b.stdout[2:], b.stdout + delim):
                row = parity.compare(case(sort=order), a, Capture(0, invalid))
                self.assertEqual(row["result"], "different")

    def test_stderr_does_not_mask_or_invent_a_match(self):
        ref = Capture(2, b"partial", b"diagnostic")
        actual = Capture(2, b"partial", b"other")
        self.assertEqual(parity.compare(case(status=2), ref, actual)["result"], "match")
        for bad in (Capture(1, b"partial"), Capture(2, b"partial\n")):
            self.assertEqual(parity.compare(case(status=2), ref, bad)["result"], "different")

    def test_signal_timeout_and_invalid_reference_never_pass(self):
        for invalid in (Capture(-9), Capture(None, error="timeout")):
            self.assertEqual(parity.compare(case(), invalid, None)["result"], "skipped")
            self.assertEqual(parity.compare(case(), Capture(0), invalid)["result"], "error")
        self.assertEqual(parity.compare(case(), Capture(1), None)["result"], "skipped")


class BoundedCommands(unittest.TestCase):
    def check(self, program, data="", **bounds):
        with tempfile.TemporaryDirectory() as root:
            return parity.execute(
                [sys.executable, "-c", program], case(stdin=data).spec, root, **bounds
            )

    def test_full_duplex_binary_data_and_early_stdin_close(self):
        data = "\0word" * 40000
        result = self.check(
            "import sys; sys.stderr.buffer.write(b'x'*300000); sys.stdout.buffer.write(sys.stdin.buffer.read())",
            data,
        )
        self.assertEqual(result, Capture(0, data.encode(), b"x" * 300000))
        self.assertEqual(self.check("pass", data), Capture(0))

    def test_hard_deadline_and_output_limits(self):
        self.assertEqual(self.check("print('hi')", limit=3), Capture(0, b"hi\n"))
        for fd, reason in [(1, "stdout-limit"), (2, "stderr-limit")]:
            self.assertEqual(
                self.check(f"import os; os.write({fd},b'0123')", limit=3).error, reason
            )
        for slow in ("", "os.close(1); os.close(2);"):
            self.assertEqual(
                self.check(f"import os,time; {slow} time.sleep(2)", timeout=0.1).error, "timeout"
            )
        self.assertEqual(parity.execute(["/no-tool"], case().spec, ".").error, "exec-error")

    def test_native_failures_exclude_oil_and_are_visible(self):
        with mock.patch.object(parity, "execute", return_value=Capture(2)) as run:
            self.assertEqual(parity.experiment(case(), "rg", ["oil"])["result"], "skipped")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(
                parity.experiment(case(files={"../escape": "bad"}), "rg", ["oil"])["native"][
                    "error"
                ],
                "fixture-error",
            )
            self.assertEqual(run.call_count, 1)

    def test_unmodified_arguments_and_shared_fixture(self):
        scenario = case(args=["--", "x", "-"], stdin="binary\0data", files={"a": "hi"})

        def observe(command, spec, root, env=parity.ENV):
            self.assertEqual(spec, scenario.spec)
            self.assertEqual((root / "a").read_text(), "hi")
            return Capture(0, b"foo")

        with mock.patch.object(parity, "execute", side_effect=observe) as run:
            result = parity.experiment(scenario, "/native/rg", ["emulator", "tool"])
            self.assertEqual(result["result"], "match")
            a, b = run.call_args_list
            self.assertEqual(a.args[0], ["/native/rg"])
            self.assertEqual(b.args[0], ["emulator", "tool"])
            self.assertEqual(a.args[2], b.args[2])
            self.assertFalse(a.args[2].exists())


class Build(unittest.TestCase):
    def test_no_emulator_fallback_or_environment_leakage(self):
        with self.assertRaises(ValueError):
            parity.runner(parity.ARM, "/no-such-qemu")
        with self.assertRaises(ValueError):
            parity.runner(parity.HOST, "unwanted")
        with mock.patch.dict(
            "os.environ", {"LD_LIBRARY_PATH": "local", "QEMU_AARCH64": "other", "QEMU_ARM64": ""}
        ):
            with mock.patch.object(
                parity, "describe_program", return_value=("/qemu", {"version": "v"})
            ) as desc:
                prefix, env, info = parity.runner(parity.ARM)
                self.assertEqual(desc.call_args.args[0], "other")
                self.assertEqual(prefix, ["/qemu"])
                self.assertEqual(env["LD_LIBRARY_PATH"], "local")
                self.assertEqual(info["kind"], "qemu")
            self.assertNotIn("LD_LIBRARY_PATH", parity.runner(parity.HOST)[1])

    def test_arm_must_reproduce_the_seed_before_it_can_execute(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root / "seeds/oil-linux-arm64"
            seed.parent.mkdir()
            seed.write_bytes(b"arm")
            sums = root / "SHA256SUMS"
            sums.write_text("bad  seeds/oil-linux-arm64\n")
            with (
                mock.patch.object(parity, "BOOT", root),
                mock.patch.object(parity.platform, "machine", return_value="x86_64"),
                mock.patch.object(parity.platform, "system", return_value="Linux"),
                mock.patch.object(
                    parity.freestanding,
                    "build_tools",
                    return_value={"compiler_sha256": "host", "sources": {}},
                ),
                mock.patch.object(parity.subprocess, "run") as run,
            ):
                for i, reason in enumerate(["checksum", "reproduce", "different image"]):
                    work = root / str(i)
                    work.mkdir()

                    def compile_image(command, i=i, **kwargs):
                        data = b"arm" if i == 2 and command[0] != "emulator" else b"wrong"
                        command[-3].write_bytes(data)

                    run.side_effect = compile_image
                    with self.assertRaisesRegex(ValueError, reason):
                        parity.build(work, [], parity.ARM, ["emulator"])
                    self.assertEqual(run.call_count, i)
                    run.reset_mock()
                    sums.write_text(parity.sha(b"arm") + "  seeds/oil-linux-arm64\n")


class Report(unittest.TestCase):
    def test_a_missing_reference_is_explicit_and_does_not_hide_other_tools(self):
        cases = [Case("odu-edge", case().spec), case()]
        with (
            mock.patch.object(parity, "select", return_value=(cases, {})),
            mock.patch.object(
                parity,
                "describe_program",
                side_effect=[
                    ValueError("missing du"),
                    ("/pinned/rg", {"version": "v", "sha256": "5" * 64}),
                ],
            ),
            mock.patch.object(parity, "build", return_value={}),
            mock.patch.object(
                parity, "experiment", return_value=parity.compare(cases[1], Capture(0), Capture(0))
            ) as experiment,
        ):
            report = parity.measure()
        self.assertEqual(parity.status(report), 2)
        self.assertEqual(report["summary"]["total"]["match"], 1)
        self.assertEqual(report["summary"]["total"]["skipped"], 1)
        self.assertEqual(experiment.call_count, 1)
        self.assertEqual(experiment.call_args.args[1], "/pinned/rg")
        self.assertIn("missing du", report["records"][0]["native"]["stderr"])
        self.assertIsNone(report["records"][0]["oil"])

    def test_summary_orders_tools_and_counts_nonzero_matches_separately(self):
        rows = [
            parity.compare(case(), Capture(0), Capture(0)),
            parity.compare(case(status=1), Capture(1), Capture(1)),
            parity.compare(case(), Capture(0), Capture(1)),
            parity.compare(case(), Capture(1), None),
            parity.compare(Case("ofd-files", case().spec), Capture(0), Capture(-9)),
        ]
        self.assertEqual(
            [parity.status({"summary": parity.summary(rows[:i])}) for i in range(1, 6)],
            [0, 0, 1, 2, 2],
        )
        summary = parity.summary(rows)
        self.assertEqual(
            summary["total"],
            {
                "selected": 5,
                "match": 2,
                "nonzero_matches": 1,
                "different": 1,
                "error": 1,
                "skipped": 1,
            },
        )
        self.assertEqual(summary["ogrep"]["selected"], 4)
        self.assertEqual(summary["ofd"]["error"], 1)

    def test_json_and_human_reports_preserve_partial_results(self):
        scenario = case()
        row = parity.compare(scenario, Capture(0, b"abc"), Capture(1, b"xyz"))
        with (
            mock.patch.object(
                parity, "select", return_value=([scenario], {"ogrep-files": {"available": 3}})
            ),
            mock.patch.object(
                parity,
                "describe_program",
                return_value=("rg", {"version": "v", "sha256": "a" * 64}),
            ),
            mock.patch.object(parity, "build", return_value={}) as build,
            mock.patch.object(parity, "experiment", return_value=row),
            mock.patch("sys.stdout", new_callable=io.StringIO) as output,
        ):
            self.assertEqual(parity.main(["--tool", "ogrep", "--json"]), 1)
            data = json.loads(output.getvalue())
            self.assertEqual(data["records"], [row])
            self.assertEqual(data["references"]["ogrep"]["name"], "rg")
            self.assertEqual(build.call_args.args[1], ["ogrep"])
            output.seek(0)
            output.truncate()
            self.assertEqual(parity.main(["--details"]), 1)
            self.assertIn("1/3 cases selected", output.getvalue())
            self.assertIn("oil exit 1", output.getvalue())


class Offline(unittest.TestCase):
    def setUp(self):
        self.cases = [case(name="first"), case(name="next", status=1)]
        self.build_info = {
            "compiler_sha256": "1" * 64,
            "target_seed_sha256": "1" * 64,
            "compiler_source_sha256": "2" * 64,
            "images": {"ogrep": "3" * 64},
            "sources": {"ogrep": {"source.oil": "4" * 64}},
        }
        self.build = self.enterContext(
            mock.patch.object(parity, "build", return_value=self.build_info)
        )
        self.enterContext(
            mock.patch.object(
                parity, "select", return_value=(self.cases, {"ogrep-files": {"available": 2}})
            )
        )
        refs = self.enterContext(
            mock.patch.object(
                parity,
                "describe_program",
                return_value=("rg", {"sha256": "5" * 64, "version": "v"}),
            )
        )
        self.enterContext(
            mock.patch.object(
                parity,
                "experiment",
                side_effect=[
                    parity.compare(self.cases[0], Capture(0, b"x"), Capture(1)),
                    parity.compare(self.cases[1], Capture(1), Capture(1)),
                ],
            )
        )
        self.report = copy.deepcopy(parity.measure())
        self.build.reset_mock()
        refs.side_effect = AssertionError("offline checks must not execute references")

    def test_offline_uses_local_manifests_and_requires_exact_build(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "study.json"
            path.write_text(json.dumps(self.report))
            with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(parity.main(["--check", str(path)]), 1)
                self.assertIn("1/2", output.getvalue())
            self.assertEqual(self.build.call_args.args[1:], (["ogrep"], parity.HOST))
            for bad in [None, {}, {"target": "linux-x64"}]:
                path.write_text(json.dumps(bad))
                with self.assertRaisesRegex(ValueError, "invalid parity report"):
                    parity.load_report(path)
        for path in [
            ("images", "ogrep"),
            ("sources", "ogrep", "source.oil"),
            ("compiler_source_sha256",),
        ]:
            self.reject(("build", *path), "6" * 64)

    def reject(self, path, value):
        changed = copy.deepcopy(self.report)
        obj = changed
        for field in path[:-1]:
            obj = obj[field]
        obj[path[-1]] = value
        with self.subTest(path=path), self.assertRaises(ValueError):
            parity.validate(changed)

    def test_metadata_order_status_and_counts_are_rechecked(self):
        rows = self.report["records"]
        for key, value in [
            ("schema", "hosted"),
            ("limits", {}),
            ("fixtures_sha256", "0" * 64),
            ("groups", {}),
            ("records", rows[:1]),
            ("records", rows[::-1]),
            ("runner", {"kind": "qemu"}),
            ("references", {}),
            ("summary", {}),
        ]:
            self.reject((key,), value)
        self.reject(("records", 0, "result"), "match")
        self.reject(("records", 0, "oil"), None)
        for field, value in [
            ("status", True),
            ("bytes", 1),
            ("sha256", "a" * 64),
            ("error", "timeout"),
            ("stderr", "\x1b[31m"),
        ]:
            self.reject(("records", 1, "oil", field), value)
        self.build.assert_not_called()

    def test_incomplete_reports_are_readable_but_do_not_pass(self):
        self.report["records"] = [
            parity.compare(self.cases[0], Capture(None, error="timeout"), None),
            parity.compare(self.cases[1], Capture(1), Capture(-9)),
        ]
        self.report["summary"] = parity.summary(self.report["records"])
        parity.validate(self.report)
        self.assertEqual(parity.status(self.report), 2)

    def test_offline_rejects_ambiguous_or_inconsistent_metadata(self):
        self.reject(("references", "ogrep", "version"), True)
        self.reject(("limits", "seconds"), float(parity.TIMEOUT))
        self.reject(("summary", "total", "match"), True)
        self.reject(("records", 1, "expected"), True)
        self.reject(("records", 1, "oil", "stdout"), "invented preview")
        self.build.assert_not_called()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.json"
            path.write_text('{"target":"linux-arm64",' + json.dumps(self.report)[1:])
            with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
                parity.load_report(path)


class Baseline(unittest.TestCase):
    def report(self, *observations):
        records = [
            parity.compare(case(name=str(index)), native, oil)
            for index, (native, oil) in enumerate(observations)
        ]
        return {
            "target": parity.HOST,
            "runner": {"kind": "native"},
            "limits": parity.LIMITS,
            "selection": {"case": "", "tools": []},
            "groups": {"ogrep-files": {"available": len(records)}},
            "references": {"ogrep": {"name": "rg", "version": "v", "sha256": "0" * 64}},
            "build": {
                "target_seed_sha256": "1" * 64,
                "sources": {"ogrep": {"file.oil": "2" * 64}},
                "images": {"ogrep": "3" * 64},
            },
            "records": records,
            "summary": parity.summary(records),
        }

    def test_new_and_changed_failures_even_with_unchanged_totals(self):
        good = (Capture(0), Capture(0))
        bad = (Capture(0), Capture(1))
        different = (Capture(0), Capture(1, b"a"))
        previous = self.report(good, bad, bad)
        current = self.report(bad, good, different)
        current["build"]["sources"]["ogrep"]["file.oil"] = "5" * 64
        current["build"]["images"]["ogrep"] = "6" * 64
        delta = parity.progress(previous, current)
        current["comparison"] = delta
        self.assertEqual(parity.status(current), 1)
        for index, key in enumerate(["regressions", "fixed", "changed_failures"]):
            self.assertEqual(delta[key], [{"group": "ogrep-files", "name": str(index)}])

    def test_native_drift_and_diagnostics_disclosed_without_false_regression(self):
        previous = self.report((Capture(0, b"/tmp/a"), Capture(1, b"", b"error 1")))
        current = self.report((Capture(0, b"/tmp/b"), Capture(1, b"", b"error 2")))
        self.assertEqual(parity.status(current), 1)
        current["comparison"] = parity.progress(previous, current)
        self.assertEqual(parity.status(current), 0)
        self.assertEqual(len(current["comparison"]["changed_native"]), 1)
        self.assertEqual(current["summary"]["total"]["different"], 1)

    def test_incompatible_inputs_and_incomplete_observations(self):
        ok = self.report((Capture(0), Capture(0)))
        bad = self.report((Capture(2), None))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            parity.progress(bad, ok)
        bad["comparison"] = parity.progress(ok, bad)
        self.assertEqual(parity.status(bad), 2)
        for field in ["target", "limits", "selection", "runner", "groups"]:
            with self.assertRaisesRegex(ValueError, field):
                parity.progress({**ok, field: None}, ok)
        with self.assertRaisesRegex(ValueError, "references"):
            parity.progress({**ok, "references": {"ogrep": {"name": "rg"}}}, ok)
        changed = copy.deepcopy(ok)
        changed["build"]["images"]["ogrep"] = "7" * 64
        with self.assertRaisesRegex(ValueError, "image changed"):
            parity.progress(ok, changed)


class Gaps(unittest.TestCase):
    def test_ranked_symptoms_have_examples_and_represent_every_difference(self):
        rows = [
            parity.compare(case(name="passed"), Capture(0), Capture(0)),
            parity.compare(case(name="timeout"), Capture(0), Capture(None, error="timeout")),
            parity.compare(case(name="skipped"), Capture(2), None),
            parity.compare(case(name="status only"), Capture(0), Capture(2)),
            parity.compare(case(name="output only"), Capture(0, b"hi"), Capture(0)),
            parity.compare(case(name="both"), Capture(0, b"hi"), Capture(2)),
        ]
        rows.extend(
            parity.compare(case(name=f"example {i}"), Capture(0), Capture(2, b"", b"unsupported"))
            for i in range(4)
        )
        groups = parity.gap_groups(rows)["ogrep"]
        self.assertEqual(len(groups), 4)
        self.assertEqual(sum(map(len, groups.values())), 7)
        with mock.patch("sys.stdout", new_callable=io.StringIO) as output:
            parity.describe_gaps(rows)
        text = output.getvalue()
        self.assertLess(text.index("example 0"), text.index("status only"))
        self.assertIn("4x", text)
        self.assertIn("unsupported", text)
        self.assertNotIn("timeout", text)
        self.assertIn("1 more", text)


class SearchIsolation(unittest.TestCase):
    def test_parent_repository_and_ignore_rules_must_not_affect_search(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            local = root / "tmp"
            local.mkdir()
            with (
                mock.patch.object(tempfile, "gettempdir", return_value=str(local)),
                mock.patch("sys.stderr", new_callable=io.StringIO),
            ):
                self.assertEqual(parity.fixture_parent(["odu"]), local.resolve())
                for marker, tool in [
                    (".git", "ofd"),
                    (".git", "ogrep"),
                    (".ignore", "ofd"),
                    (".rgignore", "ogrep"),
                    (".fdignore", "ofd"),
                ]:
                    (root / marker).touch()
                    self.assertEqual(parity.fixture_parent([tool]), Path("/tmp").resolve())
                    (root / marker).unlink()
                with (
                    mock.patch.object(Path, "exists", return_value=True),
                    self.assertRaisesRegex(ValueError, "TMPDIR"),
                ):
                    parity.fixture_parent(["ofd"])

    def test_old_search_policy_cannot_become_a_baseline(self):
        with self.assertRaisesRegex(ValueError, "isolation"):
            parity.validate({"schema": parity.SCHEMA, "target": parity.HOST}, current=False)


@unittest.skipUnless(
    (sys.platform, platform.machine()) == ("linux", "x86_64") and shutil.which("du"),
    "requires a Linux x64 host and native du",
)
class SeededCLI(unittest.TestCase):
    def smoke(self, target):
        script = Path(parity.__file__).resolve()

        def cli(*args):
            result = subprocess.run(
                [sys.executable, "-B", script, *args],
                check=False,
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(result.returncode, 0, result.stderr or result.stdout[:500])
            return json.loads(result.stdout)

        report = cli("--tool", "odu", "--case", "seven-byte block", "--target", target, "--json")
        self.assertEqual(report["target"], target)
        self.assertEqual(report["summary"]["total"]["match"], 1)
        self.assertEqual(report["records"][0]["group"], "odu-sizes")
        self.assertGreater(report["records"][0]["oil"]["bytes"], 0)
        self.assertEqual(
            report["build"]["target_seed_sha256"],
            parity.sha((parity.BOOT / f"seeds/oil-{target}").read_bytes()),
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.json"
            path.write_text(json.dumps(report))
            checked = cli("--check", path, "--baseline", path, "--json")
        self.assertEqual(checked.pop("comparison")["regressions"], [])
        self.assertEqual(checked, report)

    def test_native_seed_and_offline_round_trip(self):
        self.smoke(parity.HOST)

    @unittest.skipUnless(
        os.getenv("QEMU_ARM64") or os.getenv("QEMU_AARCH64") or shutil.which("qemu-aarch64"),
        "requires qemu-aarch64",
    )
    def test_emulated_seed_and_offline_round_trip(self):
        self.smoke(parity.ARM)


if __name__ == "__main__":
    unittest.main()
