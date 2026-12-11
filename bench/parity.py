"""Compare supported operations against native tools on independent input cases."""

import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def search(path):
    cases = [
        ("", b""),
        ("", b"\n\nx"),
        ("x", b"one\ntwo\n"),
        ("two", b"one\ntwo"),
        ("wo", b"two two\nONE\r\ntwo\r\n"),
        ("λ", "λ\nxλx\nω\n".encode()),
        ("-v", b"-v\n-v\0\0\n"),
        ("[.]", b".\n[.]\n"),
        ("fold", b"a" * 65535 + b"fold\n\n\n" + b"b" * 200000 + b"fold"),
        ("ab", (b"ba\nab\n" * 40000) + b"\xffab"),
    ]
    for pattern, data in cases:
        for mode in ([], ["-n"], ["-c"], ["-v"]):
            flags = ["-F", *mode, "--", pattern]
            ref = subprocess.run(
                ["rg", "--no-config", "-a", "--color=never", *flags],
                input=data,
                check=False,
                capture_output=True,
                timeout=10,
            )
            got = subprocess.run(
                [path, *flags], input=data, check=False, capture_output=True, timeout=10
            )
            if ref.returncode not in (0, 1) or (ref.returncode, ref.stdout) != (
                got.returncode,
                got.stdout,
            ):
                raise RuntimeError(
                    (flags, ref.returncode, got.returncode, ref.stdout[:80], got.stdout[:80])
                )
    print(f"ogrep and rg agree on {4 * len(cases)} output and exit-code checks")


def compare(folder):
    cwd = folder / "tree"
    cwd.mkdir()
    (cwd / "src").mkdir()
    (cwd / "src/empty.txt").touch()
    (cwd / ".hidden.txt").write_bytes(b"hi")
    (cwd / "src/other.oil").write_bytes(b"hello")
    (cwd / "cycle.txt").symlink_to(cwd)
    (cwd / "hard.txt").hardlink_to(cwd / ".hidden.txt")
    with (cwd / "sparse").open("wb") as f:
        f.truncate(16 * 1024 * 1024)
    records = '{"title":"油","app":{"label":"one"}}\n{"title":"escaped\\ntext"}\n{}\n'.encode()
    for program, args, reference, data in [
        ("ofd", [".txt"], ["fd", "-H", "-I", "-t", "f", "-e", "txt", "", "."], b""),
        ("ofd", [""], ["fd", "-H", "-I", "-t", "f", "", "."], b""),
        ("odu", ["--blocks512"], ["du", "-sl", "-B512", "."], b""),
        ("odu", ["--bytes"], ["du", "-sbl", "."], b""),
        ("odu", ["--kib"], ["du", "-skl", "."], b""),
        ("ojq", ["title"], ["jq", "-r", ".title"], records),
        ("ojq", ["app", "label"], ["jq", "-r", ".app.label"], records),
        ("oawk", ["|", "2"], ["gawk", "-F|", "{s+=$2} END {print s}"], b"a|1\nb|9\n"),
        ("oawk", ["::", "1"], ["gawk", "-F::", "{s+=$1} END {print s}"], b"17::x\n7::z\n"),
    ]:
        out = subprocess.check_output([folder / program, *args], input=data, cwd=cwd, timeout=10)
        oracle = subprocess.check_output(reference, input=data, cwd=cwd, timeout=10)
        if program == "ofd":
            out, oracle = [sorted(v.splitlines(keepends=True)) for v in (out, oracle)]
        if out != oracle:
            raise RuntimeError((program, args, out, oracle))
    print("ofd, odu, ojq and oawk agree with fd, du, jq and gawk on 9 more cases")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        for src in sorted((ROOT / "bench/programs").glob("*.oil")):
            subprocess.run(
                [ROOT / "target/release/oil", "build", src, "-o", dest / src.stem], check=True
            )
        search(dest / "ogrep")
        compare(dest)
