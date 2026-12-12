"""Check the Windows bundle and SSH workflow without starting any processes."""

import hashlib
import io
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


BOOTSTRAP = Path(__file__).resolve().parents[1] / "bootstrap"
PORTABLE = BOOTSTRAP / "tests/portable"
WINDOWS = BOOTSTRAP / "targets/windows"
prepare = runpy.run_path(str(PORTABLE / "windows.py"))["prepare"]
verify = runpy.run_path(str(WINDOWS / "verify-ssh.py"))
CASES = b"Passed 7 Windows x64 cases\r\n"
REPORT = b"windows-x64: 23 executed, 110 rejected\r\n"
CLEANED = b"Removed Windows test directory\r\n"


def bundle(path):
    path.mkdir()
    (path / "oil-pe.exe").write_bytes(b"test compiler")
    (path / "verify.cmd").write_bytes(b"@echo off\r\necho " + CASES)


class PortableBundle(unittest.TestCase):
    def test_same_sources_outputs_and_diagnostics_as_portable_suite(self):
        def generate(suite):
            bundle(suite)
            prepare(suite)
            return {p.name: p.read_bytes() for p in (suite / "portable").iterdir()}

        fixtures = runpy.run_path(str(PORTABLE / "verify.py"))
        programs, failures = fixtures["cases"]("windows-x64")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            named, plain, limits = fixtures["constant_limits"](root)
            files = generate(root / "one")
            self.assertEqual(files, generate(root / "two"))
            script = files.pop("verify-portable.cmd")
            expected = {f"{p}.oil": (PORTABLE / f"{p}.oil").read_bytes() for p in programs}
            expected.update({p.name: p.read_bytes() for p in (named, plain)})
            programs[named.stem] = b"2048\n"
            expected.update({f"{p}.bin": output for p, output in programs.items()})
            exact = set(fixtures["record_option_rejections"]())
            reasons = []
            for i, (message, source) in enumerate(failures + limits):
                expected[f"bad{i}.oil"] = (source + " fn main()->unit{}").encode()
                reasons.append(f": {message} at byte " if (message, source) in exact else message)
            wide = fixtures["WIDE_CALL"] + ".oil"
            expected[wide] = (PORTABLE / wide).read_bytes()
            reasons.append(": too many argument slots at byte ")

            self.assertEqual(files.keys(), expected.keys())
            for name, content in expected.items():
                self.assertEqual(files[name], content, name)
            self.assertIn(b"echo " + REPORT, script)
            text = script.decode("ascii")
            self.assertEqual(re.findall(r"\.\\actual\\([\w-]+)\.exe <nul", text), list(programs))
            self.assertEqual(re.findall(r"build ([\w.-]+) -o actual\\invalid\.exe", text),
                             [f"bad{i}.oil" for i in range(len(reasons) - 1)] + [wide])
            self.assertEqual(re.findall(r'findstr\.exe /l /c:"([^"]+)"', text), reasons)
            self.assertEqual(text.count('if not "%errorlevel%"=="2" goto failed'), len(reasons))
            self.assertEqual(text.count(r"if exist actual\invalid.exe goto failed"), len(reasons))
            self.assertIn(r"fc.exe actual\constant-limits.exe actual\literal-control.exe", text)

    def test_missing_compiler_and_existing_subdirectory(self):
        with tempfile.TemporaryDirectory() as tmp:
            suite = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                prepare(suite)
            (suite / "oil-pe.exe").touch()
            (suite / "portable").mkdir()
            marker = suite / "portable/verify-portable.cmd"
            marker.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                prepare(suite)
            self.assertEqual(marker.read_bytes(), b"keep")


class WindowsTransport(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.fail = None
        self.output = CASES + REPORT
        self.cleanup = CLEANED
        self.host = "win-64.lab_1"

    def transfer(self, script, cwd):
        if script.startswith("mkdir "):
            self.folder = script.removeprefix("mkdir ").strip()
            self.assertRegex(self.folder, r"^AppData/Local/Temp/oil-check-[0-9a-f]{32}$")
            return "mkdir"
        self.assertEqual(script, f"put suite.tar.gz {self.folder}/\n")
        archive = Path(cwd) / "suite.tar.gz"
        self.digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        with tarfile.open(archive) as tar:
            self.assertEqual(tar.extractfile("suite/oil-pe.exe").read(), b"test compiler")
            self.assertIn(CASES, tar.extractfile("suite/verify.cmd").read())
            self.assertIn(REPORT, tar.extractfile("suite/portable/verify-portable.cmd").read())
        return "upload"

    def remote(self, script):
        self.assertIn(f"Join-Path $env:USERPROFILE '{self.folder}'", script)
        if "Remove-Item" in script:
            self.assertEqual(script.count("Remove-Item -LiteralPath $dir -Recurse -Force"), 1)
            return "cleanup", self.cleanup
        self.assertLess(script.index(self.digest), script.index("tar.exe -xzf"))
        self.assertIn("cmd.exe /d /c verify.cmd\n"
                      "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\n"
                      "cmd.exe /d /c portable\\verify-portable.cmd\n"
                      "exit $LASTEXITCODE", script)
        return "run", self.output

    def command(self, args, *, input=b"", check=False, cwd=None, **kwargs):
        output = b""
        if args[0] == WINDOWS / "verify.sh":
            self.assertEqual(args[1], "--bundle")
            self.suite = args[2]
            bundle(self.suite)
            event = "build"
        else:
            self.assertIn("-oBatchMode=yes", args)
            self.assertIn("-oStrictHostKeyChecking=yes", args)
            self.assertIn(self.host, args)
            if args[0] == "sftp":
                self.assertEqual(args[1:3], ["-b", "-"])
                event = self.transfer(input.decode(), cwd)
            else:
                self.assertEqual(args[0], "ssh")
                event, output = self.remote(input.decode())
        self.events.append(event)
        result = subprocess.CompletedProcess(args, 23 if event == self.fail else 0, stdout=output)
        if check:
            result.check_returncode()
        return result

    def invoke(self):
        self.events = []
        with patch.object(sys, "argv", ["verify-ssh.py", self.host]), \
                patch("subprocess.run", side_effect=self.command), \
                patch("sys.stdout", io.StringIO()):
            verify["main"]()

    def test_invalid_alias_stops_before_build(self):
        for host in ("", "-V", "user@host", "win/dir", "win host", "host\n", "win;echo"):
            with self.subTest(host=host), patch("sys.stderr", io.StringIO()):
                self.host = host
                with self.assertRaises(SystemExit) as error:
                    self.invoke()
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(self.events, [])

    def test_success(self):
        self.invoke()
        self.assertEqual(self.events, ["build", "mkdir", "upload", "run", "cleanup"])
        self.assertFalse(self.suite.exists())

    def test_cleanup_only_after_successful_directory_creation(self):
        for failure, expected in [
            ("build", ["build"]),
            ("mkdir", ["build", "mkdir"]),  # A pre-existing directory belongs to someone else.
            ("upload", ["build", "mkdir", "upload", "cleanup"]),
            ("run", ["build", "mkdir", "upload", "run", "cleanup"]),
            ("cleanup", ["build", "mkdir", "upload", "run", "cleanup"]),
        ]:
            with self.subTest(failure=failure):
                self.fail = failure
                with self.assertRaises(subprocess.CalledProcessError) as error:
                    self.invoke()
                self.assertEqual(error.exception.returncode, 23)
                self.assertEqual(self.events, expected)
                self.assertFalse(self.suite.exists())

    def test_each_confirmation_required_once(self):
        for output in (CASES, REPORT, CASES * 2 + REPORT, CASES + REPORT * 2):
            with self.subTest(output=output):
                self.output = output
                with self.assertRaisesRegex(RuntimeError, "suite confirmation"):
                    self.invoke()
                self.assertEqual(self.events, ["build", "mkdir", "upload", "run", "cleanup"])

    def test_cleanup_requires_confirmation(self):
        self.cleanup = b""
        with self.assertRaisesRegex(RuntimeError, "Check temporary directory"):
            self.invoke()
        self.assertEqual(self.events, ["build", "mkdir", "upload", "run", "cleanup"])


if __name__ == "__main__":
    unittest.main()
