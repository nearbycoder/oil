"""Exercise the release audit and rejection paths without a compiler or peers."""

from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import verify as v


class Release(TestCase):
    def test_archive_and_evidence_need_no_local_binaries(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            report = v.report()
            v.expect(report, v.read_json(v.HERE / "evidence.json"), "report")
        groups = report["campaigns"]
        runs = [r for group in groups.values() for r in group["runs"]]
        self.assertEqual(sum(r["measured_launches"] for r in runs), 20736)
        self.assertEqual(sum(r["parity_checks"] for r in runs), 180)
        self.assertEqual(sum(r["pairs"]["losses"] for r in runs), 1399)
        self.assertEqual(sum(r["required_intervals"]["Oil faster"] for r in runs), 20)
        self.assertEqual(sum(r["control_intervals"]["Oil faster"] for r in runs), 40)
        self.assertEqual(groups["nine"]["disk_intervals"],
                         {"earlier": {"Oil slower": 8}, "later": {"Oil faster": 8}})
        self.assertEqual(len(report["untimed"]["cases"]), 15)
        self.assertEqual(len(report["peer_versions"]), 10)

    def test_release_tables_regenerate(self):
        for module, group, rounds in (("replay", "nine", 360), ("controls", "streams", 36),
                                      ("orders", "nine", None)):
            directory = v.ARCHIVE / group
            args = (["--revision", v.MEASURED, "--rounds", str(rounds), "--directory", directory]
                    if rounds else [directory])
            actual = subprocess.check_output([sys.executable, "-B", "-m", v.PASSES + "." + module, *args],
                                             cwd=v.lab.suite.ROOT)
            self.assertEqual(actual, (directory / ("results.md" if rounds else "orders.md")).read_bytes())

    def test_changed_sample_and_rewritten_manifest(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(v.ARCHIVE / "nine", root / "nine")
            directory = root / "nine"
            run = directory / "run-2.json"
            original = run.read_bytes()
            run.write_bytes(original + b" ")
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                v.audit(root)
            manifest = directory / "SHA256SUMS"
            manifest.write_text(manifest.read_text().replace(v.sha(original), v.sha(run.read_bytes())))
            with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
                v.audit(root)

    def test_even_a_balanced_permutation_swap_changes_the_schedule(self):
        directory = v.ARCHIVE / "streams"
        records = v.study.read(directory)
        rows = records[1]["rounds"]
        first, second = [next(t for t in row["trials"] if t[0] == "names") for row in rows[2:4]]
        first[1:], second[1:] = second[1:], first[1:]
        with v.controls.stream_protocol(v.read_json(directory / "pins.json"), v.MEASURED, 36):
            with self.assertRaisesRegex(ValueError, "launch order"):
                v.study.verify(records)

    def test_reject_retargeted_tag_even_if_images_match(self):
        with patch("subprocess.check_output", return_value=v.MEASURED + "\n") as git:
            with self.assertRaisesRegex(ValueError, "v0.2.0"):
                v.check_tag()
        self.assertEqual(git.call_args.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")

    def test_peer_identity_checked_before_launch(self):
        plan = v.study.read(v.ARCHIVE / "nine")[0]["plan"]
        with TemporaryDirectory() as tmp, patch("subprocess.Popen", side_effect=AssertionError):
            directory = Path(tmp)
            (directory / "bgrep").write_bytes(b"wrong image")
            with self.assertRaisesRegex(ValueError, "bgrep"):
                v.stage_peers(directory, directory, plan)

    def test_blood_version_is_checked_directly(self):
        plan = v.study.read(v.ARCHIVE / "nine")[0]["plan"]
        fake = subprocess.CompletedProcess([], 0, b"bgrep 0.0.0\n", b"")
        with patch.object(v.lab, "stage_peers"), patch("subprocess.run", return_value=fake):
            with self.assertRaisesRegex(ValueError, "version"):
                v.stage_peers(Path("."), Path("."), plan)

    def test_exact_output_and_status(self):
        def check(task, data, status=0, stderr=b""):
            proc = subprocess.CompletedProcess([], status, data, stderr)
            return v.check_output(task, "B", proc, b"a\na\nb\n")

        self.assertEqual(check("find", b"b\na\na\n"), 0)
        for args in [("find", b"a\nb\n"), ("allfiles", b"a\na\nb"), ("paths", b"b\na\na\n"),
                     ("compare", b"a\na\nb\n", 1), ("usage", b"a\na\nb\n", 0, b"warning")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                check(*args)

    def test_saved_exit_cannot_be_replaced_with_false(self):
        saved = v.read_json(v.HERE / "evidence.json")
        saved["untimed"]["cases"]["usage"]["exits"]["B"] = False
        read = v.read_json
        with patch.object(v, "read_json", side_effect=lambda p: saved if p.name == "evidence.json" else read(p)), \
                patch("sys.argv", ["verify.py"]), redirect_stderr(StringIO()) as stderr:
            with self.assertRaises(SystemExit) as exit:
                v.main()
        self.assertEqual(exit.exception.code, 1)
        self.assertIn("unexpected PERF-1 evidence", stderr.getvalue())
