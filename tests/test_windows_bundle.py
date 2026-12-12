"""Check the Windows bundle and SSH workflow without starting any processes."""

import hashlib
import io
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


BOOTSTRAP = Path(__file__).resolve().parents[1] / "bootstrap"
PORTABLE = BOOTSTRAP / "tests/portable"
PE_JSON = BOOTSTRAP / "tests/pe-json"
WINDOWS = BOOTSTRAP / "targets/windows"
prepare = runpy.run_path(str(PORTABLE / "windows.py"))["prepare"]
verify = runpy.run_path(str(WINDOWS / "verify-ssh.py"))
CASES = b"Passed 7 Windows x64 cases\r\n"
REPORT = b"windows-x64: 25 executed, 119 rejected\r\n"
JSON_REPORT = b"PE JSON: 6 successes, 51 rejections\r\n"
COMPLETE = CASES + REPORT + JSON_REPORT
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
        self.failure = None
        self.output = COMPLETE
        self.cleanup = CLEANED
        self.host = "win-64.lab_1"

    def build_pe(self, compiler, cwd, paths, name):
        path = cwd / name
        path.write_bytes(b"wrong compiler" if self.failure == "json" else b"test compiler")
        return path

    def check_pe(self, work, case, compiler, expected, pe, host):
        if case.count:
            image = b"test image"
            (work / "expected.exe").write_bytes(image)
            return {}, b'{"ok":true}\n', image
        return {}, b'{"ok":false}\n', None

    def transfer(self, script, cwd):
        if script.startswith("mkdir "):
            self.folder = script.removeprefix("mkdir ").strip()
            self.assertRegex(self.folder, r"^AppData/Local/Temp/oil-check-[0-9a-f]{32}$")
            return "mkdir"
        self.assertEqual(script, f"put suite.zip {self.folder}/\n")
        self.archive = Path(cwd) / "suite.zip"
        self.digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        with zipfile.ZipFile(self.archive) as archive:
            self.assertEqual(archive.read("suite/oil-pe.exe"), b"test compiler")
            self.assertIn(CASES, archive.read("suite/verify.cmd"))
            self.assertIn(REPORT, archive.read("suite/portable/verify-portable.cmd"))
            batch = archive.read("suite/pe-json/verify-json.cmd")
            self.assertIn(b"echo " + JSON_REPORT, batch)
            self.assertEqual(batch.count(b"oil-pe.exe check --json "), 57)
            self.assertEqual(batch.count(b'if not "%errorlevel%"=="2" goto failed'), 51)
            self.assertEqual(batch.count(b"oil-pe.exe build "), 6)
            self.assertIn(b'"%units%/bad input.oil"', batch)
            self.assertEqual(archive.read("suite/pe-json/diamond/units λ 🏁/leaf.oil"),
                             "// café\r\nconst N:u64=42;".encode())
            self.assertEqual(archive.read("suite/pe-json/diamond/expected.exe"), b"test image")
            self.assertEqual(archive.read("suite/pe-json/diamond/expected.bin"), b'{"ok":true}\n')
            self.assertEqual(archive.read("suite/pe-json/name/expected.bin"), b'{"ok":false}\n')
            self.assertNotIn("suite/pe-json/unix-path/", archive.namelist())
        return "upload"

    def remote(self, script):
        self.assertIn(f"Join-Path $env:USERPROFILE '{self.folder}'", script)
        if "Remove-Item" in script:
            self.assertEqual(script.count("Remove-Item -LiteralPath $dir -Recurse -Force"), 1)
            self.assertIn("if (Test-Path -LiteralPath $dir) { throw 'Cleanup failed' }\n"
                          "Write-Output 'Removed Windows test directory'", script)
            return "cleanup", self.cleanup
        digest = (f"if ((Get-FileHash suite.zip -Algorithm SHA256).Hash -ne '{self.digest}') "
                  "{ throw 'Bundle mismatch' }")
        extract = "[IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $dir 'suite.zip'), $dir)"
        self.assertLess(script.index(digest), script.index(extract))
        self.assertIn(extract + "\nSet-Location suite\n"
                      "cmd.exe /d /c verify.cmd\n"
                      "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\n"
                      "cmd.exe /d /c portable\\verify-portable.cmd\n"
                      "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\n"
                      "cmd.exe /d /c pe-json\\verify-json.cmd\n"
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
        result = subprocess.CompletedProcess(args, 23 if event == self.failure else 0, stdout=output)
        if check:
            result.check_returncode()
        return result

    def invoke(self):
        self.events = []
        run_path = runpy.run_path

        def load(path):
            if Path(path) != PE_JSON / "verify.py":
                return run_path(path)
            # Keep real case preparation and batch generation. Isolate verify.py's
            # import of its local cases module and replace just the compiler calls.
            with patch.object(sys, "path", sys.path.copy()), patch.dict(sys.modules):
                sys.modules.pop("cases", None)
                fixtures = run_path(path)
            return dict(fixtures, build=self.build_pe, check=self.check_pe)

        with patch.object(sys, "argv", ["verify-ssh.py", self.host]), \
                patch("runpy.run_path", side_effect=load), \
                patch("platform.machine", return_value="x86_64"), \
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
        self.assertFalse(self.archive.exists())

    def test_mismatched_json_compiler_stops_before_transfer(self):
        self.failure = "json"
        with self.assertRaisesRegex(AssertionError, "Windows bundle and PE JSON generator disagree"):
            self.invoke()
        self.assertEqual(self.events, ["build"])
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
                self.failure = failure
                with self.assertRaises(subprocess.CalledProcessError) as error:
                    self.invoke()
                self.assertEqual(error.exception.returncode, 23)
                self.assertEqual(self.events, expected)
                self.assertFalse(self.suite.exists())
                if "upload" in expected:
                    self.assertFalse(self.archive.exists())

    def test_each_confirmation_required_once(self):
        for line in (CASES, REPORT, JSON_REPORT):
            for count in (0, 2):
                with self.subTest(line=line, count=count):
                    self.output = COMPLETE.replace(line, line * count)
                    with self.assertRaisesRegex(RuntimeError, "suite confirmation"):
                        self.invoke()
                    self.assertEqual(self.events, ["build", "mkdir", "upload", "run", "cleanup"])
                    self.assertFalse(self.suite.exists())
                    self.assertFalse(self.archive.exists())

    def test_cleanup_requires_confirmation(self):
        self.cleanup = b""
        with self.assertRaisesRegex(RuntimeError, "Check temporary directory"):
            self.invoke()
        self.assertEqual(self.events, ["build", "mkdir", "upload", "run", "cleanup"])
        self.assertFalse(self.suite.exists())
        self.assertFalse(self.archive.exists())


if __name__ == "__main__":
    unittest.main()
