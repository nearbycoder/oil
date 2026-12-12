"""Compare explicit argv execution with fd -j1, using only a local recording binary."""

import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
OIL = Path(os.environ.get("CARGO_TARGET_DIR", HERE.parents[1] / "target")) / "release/oil"


def rows(data):
    """Decode the fixture's lossless wire format without decoding filenames."""
    result = []
    for line in data.splitlines():
        tag, *fields = line.split(b"|")
        assert tag == b"argv", line[:80]
        result.append([bytes.fromhex(f.decode("ascii")) for f in fields])
    return result


class Commands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name).resolve()
        cls.ofd = cls.root / "ofd"
        cls.fd = shutil.which("fd")
        assert cls.fd, "fd required for command parity tests"
        cls.data = cls.root / "search"
        (cls.data / "sub/deep").mkdir(parents=True)
        (cls.data / "-root").mkdir()
        (cls.data / "-root/-operand").touch()
        for name in (
            "-dash.txt", "two words.txt", "it's \"quoted\".txt", "line\nbreak", "{}", "plain",
            ".hidden", "sub/.profile", "sub/archive.tar.gz", "sub/deep/sample.rs",
            "sub/$(fixture)", "sub/one;two", "sub/[ab]*", "sub/back\\slash", os.fsdecode(b"bad\xff.x"),
        ):
            (cls.data / name).touch()
        cls.bin = cls.root / "bin"
        cls.bin.mkdir()
        cls.probe = cls.bin / "record 'arguments' here"
        cls.missing = cls.bin / "no such fixture"
        subprocess.run(["clang", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        HERE / "argv_fixture.c", "-o", cls.probe], check=True)
        (cls.bin / "fixture").symlink_to(cls.probe)
        build_env = os.environ.copy()
        if os.environ.get("OFD_SANITIZE"):
            # Instrument the actual Oil-generated CLI and its embedded
            # host in the same clang invocation. Leave the fixture ordinary.
            build_env["CCC_OVERRIDE_OPTIONS"] = (
                "#+-fsanitize=address,undefined +-fno-sanitize-recover=all +-O1 +-g"
            )
        subprocess.run([OIL, "build", HERE / "main.oil", "--host", HERE / "discovery.h",
                        "--lib", "pcre2-8", "--lib", "m", "-o", cls.ofd], env=build_env, check=True)
        if os.environ.get("OFD_SANITIZE"):
            symbols = subprocess.check_output(["nm", cls.ofd])
            if b"__asan_init" not in symbols or b"__ubsan_handle" not in symbols:
                raise RuntimeError("clang did not produce an instrumented ofd")
        # Keep command lookup local. The oracle and compiler use absolute paths.
        cls.env = dict(os.environ, HOME=str(cls.root), XDG_CONFIG_HOME=str(cls.root),
                       NO_COLOR="1", LC_ALL="C", PATH=str(cls.bin))

    def invoke(self, exe, args, cwd=None, workers=1):
        result = subprocess.run([exe, f"-j{workers}", *args], cwd=cwd or self.data, env=self.env,
                                capture_output=True, input=b"input to fixture", timeout=10)
        self.assertNotIn(b"Sanitizer:", result.stderr)
        self.assertNotIn(b"runtime error:", result.stderr)
        return result

    def compare(self, args, status=0, cwd=None):
        native = self.invoke(self.fd, args, cwd)
        oil = self.invoke(self.ofd, args, cwd)
        self.assertEqual(native.returncode, status, (args, native.stderr))
        self.assertEqual(oil.returncode, status, (args, oil.stderr))
        self.assertEqual(oil.stdout, native.stdout, args)
        return oil

    def test_literal_data_and_implicit_path(self):
        # Quoting, globbing, parameter expansion and command substitution
        # are all observable if the implementation ever invokes a shell.
        literal = ["", "two words", "'", '"', "--", "--version", "-X", "-n", ">", "*",
                   "$HOME", "$(fixture)", "\n", "a;b", "one\\two", "中"]
        for flag in ("-x", "--exec", "-X", "--exec-batch"):
            with self.subTest(flag=flag):
                out = self.compare(["^-dash", flag, self.probe, *literal])
                self.assertEqual(rows(out.stdout),
                                 [[*map(os.fsencode, literal), b"./-dash.txt"]])
                self.compare(["-H", flag, self.probe])
                self.compare(["-tf", flag, "fixture", "prefix", "before{}after", "tail"])
                self.compare(["-H", flag, self.probe, "{{}}", "{{/}}", "{bad}"])
                self.compare(["-H", flag, self.probe, "({})-{/}-{.}|{/.}|{//}"])
                self.compare(["-H", flag, self.probe, "prefix", "{}", "suffix"])

    def test_placeholders_and_paths(self):
        template = ["{}", "{/}", "{//}", "{.}", "{/.}", "{}:{}", "a/{}:b", "{{{}}}"]
        for opts in ([], ["-a"], ["--strip-cwd-prefix"], ["--strip-cwd-prefix=auto"],
                     ["--path-separator=::"], ["--path-separator="], ["--format={.}"],
                     ["--color=always", "--hyperlink=always"], ["-C", "sub"], ["-td"]):
            with self.subTest(opts=opts):
                self.compare(["-H", *opts, "-x", self.probe, *template])
                self.compare(["-H", *opts, "-X", self.probe, "p/{}:b"])
        for root in (".", "./sub", "sub//deep", "sub/./deep/", str(self.data / "sub")):
            self.compare(["", root, "-x", self.probe, *template])
        result = self.compare(["--strip-cwd-prefix", "^-dash", "-x", self.probe, "{}"])
        self.assertEqual(rows(result.stdout), [[b"./-dash.txt"]])
        for root in ("-root", "./-root"):
            for flag in ("-x", "-X"):
                out = self.compare(["--search-path=" + root, flag, "fixture", "--", "{}"])
                self.assertEqual(rows(out.stdout), [[b"--", os.fsencode(root) + b"/-operand"]])
        result = self.compare(["^bad", "-x", self.probe, "{}", "{/}", "{.}"])
        self.assertEqual(rows(result.stdout), [[b"./bad\xff.x", b"bad\xff.x", b"bad\xff"]])

    def test_option_boundaries_and_child_environment(self):
        for flag in ("-x", "-X"):
            self.compare(["^plain$", flag, "fixture", "--fixture-read", "{}", ";", "-H"])
            self.compare(["-Csub", flag, "fixture", "--fixture-cwd", "{}", ";", "-t", "f"])
            self.compare(["-Csub", flag, "../../bin/fixture", "--fixture-cwd"])
            self.compare(["^plain$", flag, "fixture", "--", "--help", ";", "--hidden"])
            self.compare(["-t", "f", flag, "fixture", ";", "--", "-dash"])
            self.compare(["^plain$", flag, "fixture", "left", ";", flag, "fixture", "right"])
            self.compare(["^plain$", flag + "fixture", "-H"])
            self.compare(["-H" + flag[1], "fixture", "{/}", ";", "-e", "txt"])
            self.compare(["-0", "txt", flag, "fixture", ";", flag, "fixture", "other"])
            result = self.compare(["^plain$", flag, "fixture", "--fixture-stderr"])
            self.assertEqual(result.stderr, b"message from fixture\n")
        for flag in ("--exec=", "--exec-batch=", "-x=", "-X="):
            self.compare([flag + "fixture", "plain"])
        # No command follows an unrequested -x-like filename after --.
        self.compare(["--", "-x"])

    def test_command_errors_and_no_matches(self):
        for flag in ("-x", "-X"):
            self.compare(["nomatchhere", flag, self.missing])
            self.compare(["nomatchhere", flag, ""])
            self.compare(["^plain$", flag, ""], 1)
            self.compare(["^plain$", flag, self.probe, b"bad\xff"], 2)
            self.compare(["^plain$", flag, self.missing], 1)
            self.compare(["^plain$", flag, self.probe, "--fixture-error"], 1)
            self.compare(["^plain$", flag, self.probe, "--fixture-signal"], 1)
            for ill_formed in ([flag], [flag, ";"], [flag, self.probe, ";", "--unknown"],
                               ["-1", flag, self.probe], ["-q", flag, self.probe],
                               ["--max-results=0", flag, self.probe], ["-l", flag, self.probe]):
                self.compare(ill_formed, 2)
            self.compare(["[", flag, self.probe], 1)
            self.compare(["", "absent", flag, self.probe], 1)
        self.compare(["-x", self.probe, ";", "-X", self.probe], 2)
        self.compare(["-X", self.probe, "{}", "{/}"], 2)
        self.compare(["nomatchhere", "-X", self.probe, "{}", "{}"], 2)

    def test_per_match_chain_and_batch_status(self):
        for flag in ("-x", "-X"):
            for cause in ("--fixture-error", "--fixture-signal"):
                out = self.compare(["-e", "txt", "--batch-size=2", flag, "fixture", cause, ";",
                                    flag, "fixture", "next"], 1)
                records = rows(out.stdout)
                self.assertEqual(len(records), 3 if flag == "-x" else 4)
                self.assertEqual(any(r[0] == b"next" for r in records), flag == "-X")
            self.compare(["-e", "txt", "--batch-size=2", flag, "fixture", ";",
                          flag, self.missing, ";", flag, "fixture", "next"], 1)

    def test_batch_boundaries(self):
        for n in (0, 1, 2, 4, 999):
            with self.subTest(n=n):
                out = self.compare(["-H", "--batch-size", str(n), "-X", "fixture", "start",
                                    "{/}:{}", "end", ";", "-X", "fixture", "secondary", "{.}"])
                records = rows(out.stdout)
                self.assertEqual(len(records) % 2, 0)
                for first, second in zip(records[::2], records[1::2]):
                    self.assertEqual(first[0], b"start")
                    self.assertEqual(first[-1], b"end")
                    self.assertEqual(second[0], b"secondary")
                    self.assertEqual(len(first) - 2, len(second) - 1)
                    if n:
                        self.assertLessEqual(len(second) - 1, n)

    def test_no_implicit_shell_or_dynamic_executable(self):
        # This plain text file would print a marker under an execvp shell
        # fallback. The Linux command host must report ENOEXEC instead.
        plain = self.bin / "no-shebang"
        plain.write_text("printf shell-fallback")
        plain.chmod(0o755)
        for flag in ("-x", "-X"):
            for name in (str(plain), plain.name):
                out = self.invoke(self.ofd, ["^plain$", flag, name])
                self.assertEqual((out.returncode, out.stdout), (1, b""))
            for name in ("{}", "fixture-{/}", "fixture{.}"):
                out = self.invoke(self.ofd, ["^plain$", flag, name])
                self.assertEqual((out.returncode, out.stdout), (2, b""))

    def test_parallel_request_keeps_commands_serial(self):
        for flag in ("-x", "-X"):
            for workers in (2, 8):
                for args, status in (
                    (["-H", "--batch-size=3", flag, "fixture", "--", "{}"], 0),
                    (["-H", flag, "fixture", "--fixture-error"], 1),
                    ([flag, "fixture-{/}"], 2),
                ):
                    serial = self.invoke(self.ofd, args)
                    result = self.invoke(self.ofd, args, workers=workers)
                    self.assertEqual(result.returncode, status, result.stderr)
                    self.assertEqual(result.stdout, serial.stdout)
                self.assertEqual(self.cancel(self.ofd, flag, signal.SIGTERM, workers=workers),
                                 -signal.SIGTERM)

    def cancel(self, exe, flag, sig, group=False, stubborn=False, workers=1):
        mode = "--fixture-stubborn" if stubborn else "--fixture-wait"
        # Work in a fresh session. The process group contains only the
        # search command and our local fixture, never the test runner.
        with subprocess.Popen([exe, f"-j{workers}", "--batch-size=1", flag, "fixture", mode],
                              cwd=self.data, env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 3)[0], "no fixture child")
                line = proc.stdout.readline()
                self.assertTrue(line.startswith(b"ready "), line)
                child = int(line.split()[1])
                if group:
                    os.killpg(proc.pid, sig)
                else:
                    proc.send_signal(sig)
                out, _ = proc.communicate(timeout=3)
                self.assertEqual(out, b"", "a later command started after cancellation")
                if exe == self.ofd:
                    with self.assertRaises(ProcessLookupError):
                        os.kill(child, 0)
                return proc.returncode
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()

    def test_cancellation(self):
        for flag in ("-x", "-X"):
            for sig in (signal.SIGINT, signal.SIGTERM):
                native = self.cancel(self.fd, flag, sig, group=True)
                self.assertEqual(native, -sig)
                self.assertEqual(self.cancel(self.ofd, flag, sig, group=True), native)
                self.assertEqual(self.cancel(self.ofd, flag, sig), native)
            self.assertEqual(self.cancel(self.ofd, flag, signal.SIGINT, stubborn=True),
                             -signal.SIGINT)

    def test_inherited_ignored_child_signal(self):
        for flag in ("-x", "-X"):
            # Change the disposition only in the test subprocess.
            run = subprocess.run([self.ofd, "^plain$", flag, "fixture"], cwd=self.data,
                                 env=self.env, capture_output=True, timeout=3,
                                 preexec_fn=lambda: signal.signal(signal.SIGCHLD, signal.SIG_IGN))
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(rows(run.stdout), [[b"./plain"]])

    def test_oversized_expansion_does_not_run(self):
        for flag in ("-x", "-X"):
            out = self.invoke(self.ofd, ["^plain$", flag, "fixture", "{}" * 20000])
            self.assertEqual((out.returncode, out.stdout), (1, b""))

    def test_automatic_batch_split(self):
        many = self.root / "many"
        many.mkdir()
        for i in range(2300):
            (many / f"{i:04}.txt").touch()
        prefix = "a" * 1024
        out = self.invoke(self.ofd, ["--batch-size=0", "-X", "fixture", "before", prefix + "{}",
                                     "after"], many)
        self.assertEqual(out.returncode, 0, out.stderr)
        batches = rows(out.stdout)
        self.assertGreater(len(batches), 1)
        actual = []
        for batch in batches:
            self.assertEqual((batch[0], batch[-1]), (b"before", b"after"))
            actual.extend(batch[1:-1])
        self.assertEqual(sorted(actual),
                         [f"{prefix}./{i:04}.txt".encode() for i in range(2300)])


if __name__ == "__main__":
    unittest.main()
