"""Compare the Oil CLI with jq, using a supplied executable or a fresh build."""

import subprocess
import sys
import tempfile
from pathlib import Path


HERE = Path(__file__).resolve().parent


def build(binary):
    subprocess.run(
        [
            HERE.parents[1] / "target/release/oil",
            "build",
            HERE / "main.oil",
            "--host",
            HERE / "query.h",
            "--lib",
            "jq",
            "-o",
            binary,
        ],
        check=True,
    )
    return binary


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        ojq = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else build(root / "ojq")
        count = 0

        def run(binary, args, data):
            return subprocess.run(
                [binary, *args], input=data, cwd=root, capture_output=True, timeout=5
            )

        def compare(args, data=b""):
            nonlocal count
            reference = run("jq", args, data)
            actual = run(ojq, args, data)
            assert (actual.returncode, actual.stdout) == (reference.returncode, reference.stdout), (
                args,
                actual,
                reference,
            )
            count += 1

        (root / "a.json").write_bytes(b"1\n2\n")
        (root / "b.json").write_bytes(b"3\n")
        compare([], b'{"key": [true, null]}')
        compare([".a // 42"], b'{"a":0} {}')
        compare(["map(select(. > 1) | . * 2)"], b"[1, 2, 3]")
        compare(["."], b"")
        compare([".", "-"], b"true\nfalse")
        compare(["reduce inputs as $v (. + $v)", "a.json", "b.json"])
        compare(["[input_filename, input_line_number, .]", "a.json", "-", "b.json"], b"9\n")
        compare([".", "missing.json"])
        compare([".[]"], b"false")
        compare(["."], b"{invalid}")
        compare(["1+"], b"1")
        print(f"ojq CLI passed {count} jq comparisons")


if __name__ == "__main__":
    main()
