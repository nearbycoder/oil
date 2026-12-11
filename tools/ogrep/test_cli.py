"""Check the compiled Oil CLI against deterministic, single-threaded ripgrep."""

import select
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[2] / "out" / "bin" / "ogrep"
SAMPLE = b"one\nOne two\ntwo=2\n-one\n--\nfinal line"


def live_output(command, flags, immediate, cwd):
    # Compare visibility while the writer is still open, then verify final bytes.
    with subprocess.Popen(
        [*command, *flags, "one"], cwd=cwd, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ) as proc:
        try:
            proc.stdin.write(b"one\n")
            proc.stdin.flush()
            visible = bool(select.select([proc.stdout], [], [], 3 if immediate else 0.1)[0])
            out, err = proc.communicate(timeout=10)
            assert (visible, out, err, proc.returncode) == (immediate, b"one\n", b"", 0), (
                command, flags, visible, out, err, proc.returncode
            )
        finally:
            if proc.poll() is None:
                proc.kill()


def verify(binary):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "data file").write_bytes(b"one\nthree\n")
        (root / "more").write_bytes(b"ONE\none one\ntwo\n")
        (root / "none").write_bytes(b"unrelated\n")
        (root / "empty").touch()
        (root / "--name").write_bytes(b"-one\ntwo\n")
        (root / "patterns").write_bytes(b"^one\r\ntwo=2\n")
        count = 0

        def check(*args, data=SAMPLE, stdin=None):
            nonlocal count
            count += 1

            def run(*command):
                if stdin is not None:
                    stdin.seek(0)
                return subprocess.run(
                    [*command, *args],
                    cwd=root,
                    stdin=stdin,
                    input=data if stdin is None else None,
                    capture_output=True,
                    timeout=10,
                )

            ref = run("rg", "--no-config", "--color=never", "-j1")
            actual = run(binary)
            if (actual.returncode, actual.stdout) != (ref.returncode, ref.stdout):
                source = stdin.name if stdin is not None else data[:100]
                raise AssertionError((args, source, ref, actual))
            if "--no-messages" in args and actual.stderr:
                raise AssertionError((args, actual.stderr))

        # Branding and linked PCRE2 versions vary. Compare statuses, then
        # check which action won and that no search results were appended.
        info = [
            (["-h"], b"Usage: ogrep"), (["--help"], b"Usage: ogrep"),
            (["--version"], b"ogrep (Oil)"), (["-V"], b"ogrep (Oil)"),
            (["-nhV"], b"ogrep (Oil)"), (["-Vh"], b"Usage: ogrep"),
            (["one", "--help", "missing"], b"Usage: ogrep"),
            (["--json", "--version"], b"ogrep (Oil)"),
            (["--type-list", "--help"], b"Usage: ogrep"),
            (["--pcre2-version"], b"PCRE2 "),
            (["--help", "--pcre2-version"], b"PCRE2 "),
        ]
        for args, prefix in info:
            for command in [["rg", "--no-config"], [binary]]:
                result = subprocess.run(
                    [*command, *args], input=SAMPLE, cwd=root, capture_output=True, timeout=10
                )
                assert result.returncode == 0 and not result.stderr, result
            assert result.stdout.startswith(prefix), result
            if prefix == b"Usage: ogrep":
                assert b"--files" in result.stdout and b"--type-list" in result.stdout
            else:
                assert result.stdout.count(b"\n") == 1, result
        for flags, immediate in [
            (["--line-buffered"], True),
            (["--block-buffered", "--line-buffered"], True),
            (["--line-buffered", "--block-buffered"], False),
            (["--line-buffered", "--no-line-buffered"], False),
            (["--line-buffered", "--no-block-buffered"], False),
        ]:
            for command in [["rg", "--no-config", "-j1"], [binary]]:
                live_output(command, flags, immediate, root)
            count += 1
        check("--", "--help", data=b"--help\n")
        check("-e", "--version", data=b"--version\n")
        check("--version=invalid")
        check("--help=")
        check("--help", "--unknown")
        check("-nhX")
        check("one")
        check("absent")
        check("one", "-")
        check("-")
        check("")
        check("--", "-one")
        check("--", "--")
        check("--no-config", "--color=never", "--ignore-case", "^one")
        check("--color", "never", "--regexp=two=2")
        check("--regexp=one", "--regexp", "two")
        check("--regexp=")
        check("--regexp", "--")
        check("one", "data file")
        check("data file", "--regexp", "three")
        check("--regexp=-one", "--", "--name")
        check("--file=patterns")
        check("--file", "patterns", "--regexp", "final")
        check("--file", "-", "data file", data=b"three\n")
        check()
        check("--")
        check("--regexp")
        check("--file", "missing")
        check("one", "missing")
        check("--color")
        check("--ignore-case=true", "one")
        check("--no-config=", "one")
        check("--unknown", "one")
        check("[")

        check("--no-config", "--color=never", "-a", "-e", "one", "--", "-")
        check("-a", "one", data=b"before\0one\n")
        check("-e", "-one")
        check("-e", "--")
        check("-e--")
        check("-e=")
        check("-e==")
        check("-etwo=2")
        check("-e", "one", "-etwo", "-e=final")
        check("-fpatterns")
        check("-if=patterns")
        check("-f", "patterns", "-e", "final")
        check("-inf-", "data file", data=b"ONE\n")
        check("-Fin", "one")
        check("-niFe=one")
        check("-iNe", "one", "-n")
        check("-is", "one")
        check("-si", "one")
        check("-Sw", "one")
        check("-ixv", "one")
        check("-Poe", "(?<=-)one")
        check("--engine=pcre2", "(?<=-)one")
        check("--engine", "auto", r"^(\w+) \1$", data=b"one one\none two\n")
        check("--engine=default", "one")
        check("--engine=unknown", "one")
        check("-Hnb0", "one")
        check("-HInN", "one")
        check("-l0", "one")
        check("-q", "one")
        check("-q", "absent")
        check("-c", "one")
        check("-oc", "one", data=b"one one\none\n")
        check("-im1", "one")
        check("-m=2", "one")
        check("-m", "0", "one")
        check("-m", "-1", "one")
        check("-m2n", "one")
        check("--max-count=1", "one")
        check("--max-count", "18446744073709551616", "one")
        check("-ior<$1>", "(one)")
        check("-r=", "one")
        check("-r", "--", "one")
        check("--replace=$2=$1", "(o)(ne)")
        check("--replace", "a=b", "one")
        check("-e")
        check("-im")
        check("-r")
        check("-f")
        check("-i=one")
        check("-i!", "one")

        check("one", "data file", "more")
        check("one", "data file", "none")
        check("one", "more", "more")
        check("one", "-", "more")
        check("one", "more", "-")
        check("-", "-")
        check("-", "data file", "-")
        check("-e-", "-")
        check("-eone", "--", "--name", "more")
        check("data file", "-ne", "one", "more", "-i")
        check("data file", "more", "-fpatterns")
        check("-f", "-", "data file", "more", data=b"three\ntwo\n")
        check("-f-", "-", data=b"one\n")
        check("-f-", "-f-", "more", data=b"one\n")
        check("-nI", "one", "data file", "more")
        check("-InH", "one", "data file", "more")
        check("-H", "one", "more", "--no-filename", "data file")
        check("-I", "--vimgrep", "one", "more")
        check("--heading", "-n", "one", "data file", "none", "more")
        check("-c0", "one", "data file", "more", "empty")
        check("--count-matches", "--include-zero", "one", "more", "none", "empty")
        check("-m1", "one", "data file", "more")
        check("-l0", "one", "data file", "none", "more")
        check("--files-without-match", "one", "data file", "none", "empty")
        check("one", "none", "empty")
        check("one", "missing", "more")
        check("one", "data file", "missing")
        check("--no-messages", "one", "more", "missing")
        check("-q", "one", "missing", "more")
        check("-q", "one", "more", "missing")
        check("-q", "one", "none", "missing")
        check("--regexp", "one", "data file", "-i!")

        groups = b"0\n1\n2\nhit\n4\n5\n6\n7\n8\n9\nhit\nhit\n12\n13\n"
        for flags in [
            ["-C", "1"],
            ["-A2"],
            ["-B=2"],
            ["-HC1", "--column", "-b"],
            ["-C+1", "-m+1"],
            ["--context=1", "--context-separator", "<=>"],
            ["--context", "1", "--context-separator="],
            ["--context", "1", "--no-context-separator"],
            ["--before-context=2", "--after-context", "1"],
            ["-B2", "-A1", "--context-separator=..."],
            ["-A0", "-C2"],
            ["-C2", "-A0"],
            ["-B0", "-C2"],
            ["-B1", "-A1", "-C3"],
            ["-C1", "-A1", "-C3"],
            ["-A1", "--passthru"],
            ["-C2", "--passthru", "-A1"],
            ["-A1", "--passthru", "-C2"],
            ["-vC1", "--no-context-separator"],
            ["-m1", "-A2"],
            ["--stop-on-nonmatch"],
            ["-B1", "-A1", "-Cbad"],
            ["-A-1"],
            ["--context="],
        ]:
            check("-n", *flags, "hit", data=groups)
        check("-nC")
        check("one", "--context-separator")
        check("-nB1", "one", "data file", "-A", "1", "more", "--heading")
        check("-nB1", "one", "data file", "-A", "1", "more", "--no-context-separator")
        check("-nbo", "--column", "one", data=b"\xc3\xa9 one one\n")
        check("--vimgrep", "one", data=b"one one\n")
        check("--null-data", "-nbo", "one", data=b"one\nfoo\0two\0one\0")
        check("--crlf", "-nb", "one$", data=b"one\r\nnext\r\none\r\n")

        # A redirected regular file uses the block filter, unlike a pipe.
        records = root / "records"
        for stride in (2, 17):
            group = b"hit twice: hit\n" + b"hi!\n" * (stride - 1)
            records.write_bytes(group * (20_000 // stride) + b"hit")
            with records.open("rb") as source:
                check("-Fc", "hit", stdin=source)
                check("-Fn", "hit", stdin=source)

        # The first block has already produced output when the NUL is seen.
        # In count mode only stdin treats NUL as a record boundary.
        records.write_bytes(b"hit\n" + b"x\n" * 32766 + b"hit\0hit\nlast hit")
        with records.open("rb") as source:
            for flags in [("-Fn",), ("-Fc",), ("-Fn", "--binary"), ("-Fan",), ("-FanC1",)]:
                check(*flags, "hit", stdin=source)
                check(*flags, "hit", "records")

        for data in [b"hit\0hit\nnext", b"hi\0t\n"]:
            records.write_bytes(data)
            check("-FnC1", "hit", "records")
            check("-Fn", "hit", "records")

        # rg 16 rejects repeated stdin paths before writing any results.
        repeated = subprocess.run(
            [binary, "one", "more", "-", "-"], cwd=root, input=SAMPLE, capture_output=True, timeout=10
        )
        if (repeated.returncode, repeated.stdout) != (2, b""):
            raise AssertionError(repeated)
        (root / ".record.RS").touch()
        for flags in [
            ["-."], ["-.g*.RS"], ["--glob-case-insensitive", "-g*.rs"],
            ["-g*.rs", "--glob-case-insensitive"], ["--no-glob-case-insensitive", "--iglob=*.RS"],
        ]:
            check("--files", "--sort=path", *flags, ".")
        if b"--glob-not" in subprocess.check_output(["rg", "--no-config", "--help"]):
            check("--files", "--sort=path", "-Grecords", ".")
            check("--files", "--sort=path", "-.G", "*.RS", ".")
            check("--files", "--sort=path", "--glob-not=!*.RS", ".")
        (root / "sub").mkdir()
        (root / "sub/log").write_bytes(b"one\ntwo\n")
        check("--path-separator", ":", "-H", "one", "sub/log")
        check("--path-separator=!", "-n", "two", "sub")
        check("--path-separator=\\0", "--files", "sub")
        check("--path-separator=::", "--files", "sub")
        check("--files", "")
        check("one", "")
        (root / ".ignore").write_text("records\n")
        for flags in [
            ["-u"], ["-uu"], ["-uuu"], ["-uuuu"], ["-u", "--ignore"],
            ["-u", "--ignore", "-u"], ["-uu", "--no-hidden"],
            ["-uu", "--no-hidden", "-u"], ["--no-ignore", "-u"],
            ["-u", "--ignore-dot"], ["--ignore-dot", "-u"],
            ["--no-ignore", "--ignore-dot"], ["--unrestricted", "--unrestricted"],
            ["--one-file-system"], ["--one-file-system", "--no-one-file-system"],
        ]:
            check("--files", "--sort=path", *flags, ".")
        (root / "sub/page.oil").write_text("one\n")
        (root / "sub/foo.rs").write_text("two\n")
        (root / "sub/script.py").touch()
        check("--files", "--sort=path", "--type-add", "code:include:rust,py", "-tcode", "sub")
        check("--files", "--type-clear", "rust", "--type-add=rust:*.oil", "-trust", "sub")
        check("--type-add=code:*.oil", "--type=code", "one", "sub")
        check("-tcode", "--type-add=code:include:rust,py", "two", "sub")
        check("--files", "--type-add=code:*.oil", "--type-not=code", "--sort=path", "sub")
        check("--files", "--type-add", "invalid:name:glob", "sub")
        check("--type-list", "--type=badtype")
        if b"ripgrep 16.0.0 " in subprocess.check_output(["rg", "--version"]):
            check("--type-list")
            check("--type-list", "--type-add", "tool:include:rust,py", "--type-clear=py")
            check("--type-add=tool:*.oil", "--type-list", "ignored")
            check("--type-list", "--files", "--sort=path", "sub")
        check("--files", "--sortr=path", "sub", "sub/log", "more")
        check("--files", "--sort-files", "sub")
        check("--sort=modified", "-n", "one", "sub")
        check("--sortr", "modified", "-l", "one", "sub", "more")
        check("--sort=invalid", "one", "sub")
        # --in and --in0 arrived in ripgrep 16. Preserve literal names,
        # ordering among positionals and preflight failures before output.
        if b"--in=INPUTFILE" in subprocess.check_output(["rg", "--no-config", "--help"]):
            (root / "line\nbreak").write_text("one\n")
            (root / "odd\udcff").write_text("one\n")
            lists = {
                "paths": b"data file\nmore\n",
                "single": b"data file",
                "last": b"more\n",
                "blank": b"\n",
                "blanks": b"\nmore\n\n",
                "missing-path": b"more\nmissing\ndata file\n",
                "dash": b"-\n",
                "duplicate": b"-\n-\n",
                "literal": b"--name\ndata file\nodd\xff\n",
                "paths0": b"more\0line\nbreak\0data file\0",
                "crlf": b"data file\r\nmore\r\n",
                "partial": b"more\r",
                "mixed": b"more\0data file\n",
            }
            for name, contents in lists.items():
                (root / name).write_bytes(contents)
            for name in [*lists, "empty", "missing"]:
                check("one", "--in", name)
                check("--files", "--in=" + name)
            for args in [
                ["--in", "single", "one"], ["--in", "paths", "one", "more"],
                ["--in", "paths"], ["--in", "single", "-e", "one"],
                ["one", "more", "--in", "single", "--in", "last", "more"],
                ["one", "more", "--in", "missing"], ["one", "--in", "empty", "more"],
                ["--files", "--in", "single", "--in0", "paths0"],
                ["--files", "--in0", "empty"], ["--in", "-", "one"],
                ["--in", "-", "one", "-"], ["--files", "--in", "-", "--in", "-"],
                ["--in", "-", "-f", "-"], ["--in", "single", "-f", "-"],
                ["--in", "paths", "-f", "-"], ["--in0=paths0", "one"],
                ["--in", "dash", "one", "more"], ["--in", "single", "one", "-"],
                ["--in", "single", "one", "--in", "dash"],
                ["--in", "single", "--", "one", "--name"],
                ["--in", "paths", "--sortr=path", "--files", "more"],
            ]:
                check(*args, data=b"more\ndata file\n")
            check("--in0", "-", "--files", "-0", data=b"more\0line\nbreak\0")
            check("--in0", "-", "one", data=b"line\nbreak\0more")
            check("--in", "-", "one", data=b"-\n")
        print(f"{count} ogrep CLI parity checks and {len(info)} information checks passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT)
