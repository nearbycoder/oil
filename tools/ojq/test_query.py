"""Compare the libjq adapter with jq, independent of the Oil flag parser."""

import os
import shlex
import subprocess
import tempfile
from pathlib import Path


def main():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        binary = path / "query"
        subprocess.run(
            [
                "clang",
                "-std=gnu11",
                *shlex.split(os.getenv("CFLAGS", "-O3")),
                Path(__file__).with_suffix(".c"),
                "-ljq",
                "-o",
                binary,
            ],
            check=True,
        )
        count = 0

        def compare(query, data="", flags=(), files=()):
            nonlocal count
            options = []
            native = []
            for flag in flags:
                name, *args = flag if isinstance(flag, tuple) else (flag,)
                options.extend((name, *[""] * (2 - len(args)), *args))
                native.extend(("--" + name, *args))

            def run(command):
                proc = subprocess.run(
                    [*command, *files],
                    input=data.encode(),
                    capture_output=True,
                    cwd=path,
                    check=False,
                    timeout=5,
                )
                if b"Sanitizer" in proc.stderr or b"runtime error:" in proc.stderr:
                    raise RuntimeError(proc.stderr.decode())
                return proc.returncode, proc.stdout

            ref = run(["jq", *native, query])
            got = run([binary, *options, "--", query])
            assert got == ref, (query, flags, files, got, ref)
            count += 1

        (path / "a.json").write_text("1\n2\n")
        (path / "b.json").write_text("3\n")
        compare(".a // 0", '{"a":3}\n{}')
        compare("map(. * 3)", "[1,2,3]")
        compare("reduce inputs as $v (. + $v)", files=("a.json", "b.json"))
        compare("[input_filename,input_line_number,.]", files=("a.json", "-", "b.json"), data="9")
        compare(".", files=("missing",))
        compare(".", "false\nnull\n", ["exit-status"])
        compare("empty", "null", ["exit-status"])
        compare("select(. > 0)", "1 -1", ["exit-status"])
        compare("1+", "null")
        compare(".", "{bad json}")
        compare(".[]", "false")
        print(f"libjq adapter passed {count} jq comparisons")


if __name__ == "__main__":
    main()
