"""Compare the standalone Oil filesystem walker against GNU du in isolated trees."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def compare(root, *args, stdin=b""):
    options = dict(input=stdin, capture_output=True, timeout=20, cwd=root,
                   env={k: v for k, v in os.environ.items() if k in ("PATH", "LD_LIBRARY_PATH")}
                   | {"LC_ALL": "C"})
    expected = subprocess.run(["du", *args], **options)
    actual = subprocess.run([*sys.argv[1:], *args], **options)
    assert actual.returncode == expected.returncode and actual.stdout == expected.stdout, (
        args, actual.returncode, expected.returncode, actual.stderr[:150], expected.stderr[:150],
        actual.stdout[:500], expected.stdout[:500])
    if expected.returncode:
        assert actual.stderr, args


def paths(root):
    folder = root / "data"
    sub = folder / "sub"
    sub.mkdir(parents=True)
    (sub / "nested").mkdir()
    (folder / "e").touch()
    (sub / "nested" / "regular").write_bytes(b"x" * 4231)
    (folder / "shared").write_bytes(b"h" * 117)
    (sub / "alias").hardlink_to(folder / "shared")
    (sub / "text").symlink_to("../shared")
    (sub / "loop").symlink_to("..")
    (root / "entry").symlink_to("data")
    (root / "bad").symlink_to("missing")
    (root / "second").symlink_to("entry")
    (root / "sibling").hardlink_to(folder / "shared")
    (root / "-c").write_bytes(b"new")
    (root / "weird\n\t油").write_bytes(b"\n")
    (root / "non-utf8-\udcff").write_bytes(b"\0")
    os.mkfifo(sub / "fifo")
    with (sub / "sparse").open("wb") as output:
        output.truncate(2**34 + 17)

    for opts in [(), ("-skl", "."), ("-sbl", "."), ("-s",), ("-a0b",),
                 ("-b", "--", "-c", "weird\n\t油"), ("--bytes", "--all", "data"),
                 ("--summarize", "--total", "entry", "bad", "missing", "sibling"),
                 ("-c", "data", "-b", "sibling"), ("-kml", "."), ("--all", "--summarize"),
                 ("-s", "data/", "entry/"), ("--count-links", "--inodes", "-ac"),
                 ("-ab", "second///"), ("-L", "-ac", "bad", "sibling"), ("--", ""),
                 ("-x", "--all", "-A", "data"), ("--one-file-system", "-Scb", "data"),
                 ("-amc", "."), ("--unknown",), ("-q",), ("-b", "data", "--", "-c")]:
        compare(root, *opts)

    for policy in ([], ["-D"], ["-H"], ["-L"], ["-Ll"], ["-LP"],
                   ["--dereference-args"], ["--dereference", "--no-dereference"]):
        for flags in (["-abc"], ["--inodes", "-a0c"], ["-skc"], ["-Sc", "-b"]):
            compare(root, *policy, *flags, "entry", "data", "sibling", "bad", "second/")
            compare(root, *policy, *flags, "data")


def scales(root):
    values = [0, 1, 999, 1000, 1001, 1023, 1024, 1025, 9999, 10001, 10137, 10138,
              10240, 10241, 999001, 1047552, 1047553, 1048576, 10**9 + 1, 2**40 + 1]
    names = [str(v) for v in values]
    for value, name in zip(values, names):
        with (root / name).open("wb") as output:
            output.truncate(value)
    for size in ("1", "0x40", "010", "7", "3000", "K", "kB", "KB", "KiB", "M", "MB",
                 "MiB", "2KiB", "5MB", "GiB", "TiB", "PiB", "EiB", "human-readable", "si"):
        compare(root, "-bc", "-B" + size, *names)
        compare(root, "--apparent-size", "--block-size=" + size, *names)
    for threshold in ("0", "1K", "-1KB", "10138", "-1024", "10K", "2MiB", "1G"):
        compare(root, "-bkc", "-t", threshold, *names)
        compare(root, "-bh", "--threshold=" + threshold, *names)
    for flags in (["-bh"], ["-cb", "--si"], ["-b", "--human-readable"],
                  ["-bk", "-B", "7"], ["--inodes", "-BMB"], ["-b", "-B", "0"], ["-B"],
                  ["-b", "-t-0"], ["-b", "-B0x"], ["--block-size="], ["-B1Mi"],
                  ["-B1e"], ["-B18446744073709551616"], ["-B18446744073709551615K"],
                  ["-t9223372036854775808"], ["-t-9223372036854775809"]):
        compare(root, *flags, *names)
    for depth in ("0", "1", "2", "3", "4", "-1", "0x2", "99999999999999999999"):
        compare(root, "-abc", "--max-depth=" + depth, "data")
        compare(root, "-bLd" + depth, "data")
        compare(root, "-s", "-d", depth, "data")


def lists(root):
    (root / "literal?").touch()
    (root / "literal*").touch()
    (root / "part9.log").touch()
    (root / "partx.log").touch()
    (root / "ignore").write_bytes(b"sub  \n\n*.log\r\nsibling")
    for pattern in ("*.log", "part?.log", "part[0-9].log", "part[!0-9].log",
                    "part[^x].log", "literal\\?", "literal\\*", "data/*/alias",
                    "*/sub", "d*/*/nest*", "sub/loop", "shared", "no-match"):
        compare(root, "-bac", "--exclude=" + pattern, ".")
    samples = ["part" + char for char in "9xFZ+ ]-\t\x01\x7f\udcff"]
    for name in [*samples, "key\\", "*\\"]:
        (root / name).touch()
    for name in "alpha alnum digit lower upper blank cntrl graph print punct space xdigit".split():
        compare(root, "-bc", f"--exclude=part[[:{name}:]]", *samples)
        compare(root, "-bc", f"--exclude=part[![:{name}:]F]", *samples)
    for pattern in [r"part[\]]", r"part[\-]", "part[!]-]", "part[[:digit:]A-Z]"]:
        compare(root, "-bc", "--exclude=" + pattern, *samples)
    for pattern in ["key\\", "\\*\\", "*\\", "/*", "/sub"]:
        compare(root, "-abc", "--exclude=" + pattern, "data//sub", "key\\", "*\\")
    compare(root, "-bc", "-X-", "key\\", "*\\", stdin=b"key\\\n\\*\\\n")
    compare(root, "-ab", "-Xignore", "--exclude", "literal*", ".")
    compare(root, "-ab", "--exclude-from=-", ".", stdin=b"sub\r\n\n*.log")
    compare(root, "-bc", "--exclude-from", "missing", ".")
    compare(root, "-bc", "--files0-from=missing")
    compare(root, "-bc", "--files0-from=-", "data")
    compare(root, "-bc", "--files0-from=data")
    # Read errors after a successful open still produce the grand total.
    # Missing list files fail before producing any output.
    for data in (b"", b"entry\0-\0sibling", b"data\0\0entry", b"data\0entry\0data\0",
                 b"missing\0sibling", b"sibling\0" * 513 + b"entry"):
        (root / "list").write_bytes(data)
        compare(root, "-bc", "--files0-from", "list")
        compare(root, "-ab", "--exclude=loop", "--files0-from=-", stdin=data)

    # Split a long valid name across packed input reads and process a
    # list larger than the entire old one-cell-per-byte list workspace.
    long_name = b"./" * 2000 + b"sibling"
    for data in (b"sibling\0" * 16383 + long_name + b"\0entry", (long_name + b"\0") * 300):
        (root / "list").write_bytes(data)
        compare(root, "-bc", "--files0-from=list")
        compare(root, "-bc", "--files0-from=-", stdin=data)


def lab_cases():
    sys.path.insert(0, str(REPO / "bench"))
    from fixtures import prepare

    cases = json.loads((REPO / "tests/cases/odu-sizes.json").read_text())
    for spec in cases:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prepare(root, spec)
            compare(root, *spec["args"], stdin=spec.get("stdin", "").encode())
    print(f"Verified all {len(cases)} odu-sizes scenarios")


def limits(root):
    names = root / "names"
    names.mkdir()
    for n in [1, 2, 3, 4, 7, 8, 9, 250, 251, 252, 253, 254, 255]:
        (names / ("u" * n)).write_bytes(b"x" * n)
    (names / "linked").hardlink_to(names / "uu")
    for flags in ("-ab", "-sbl", "-skl", "-sb", "-s", "-bS"):
        compare(root, flags, "names")

    # Open the final directory by descriptor to avoid counting the
    # temporary directory prefix against the test's own path length.
    edge = Path("edge")
    (root / edge).mkdir()
    for _ in range(16):
        edge = edge / ("d" * 246)
        (root / edge).mkdir()
    limit = 4095 - len(str(edge)) - 1
    fd = os.open(root / edge, os.O_DIRECTORY)
    try:
        for n in (limit - 1, limit):
            os.close(os.open("f" * n, os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=fd))
        compare(root, "-ab", "edge")
        os.close(os.open("f" * (limit + 1), os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=fd))
        proc = subprocess.run([*sys.argv[1:], "-sbl", "edge"], cwd=root,
                              capture_output=True, timeout=20)
        assert proc.returncode == 1 and b"path exceeds 4095 bytes" in proc.stderr, proc
    finally:
        os.close(fd)

    proc = subprocess.run([*sys.argv[1:], "--files0-from=-"], input=b"x" * 1120201 + b"\0names/uu",
                          cwd=root, capture_output=True, timeout=20)
    assert proc.returncode == 1 and proc.stdout.endswith(b"\tnames/uu\n") and b"invalid name" in proc.stderr


def deep(root):
    path = root / "deep"
    path.mkdir()
    for n in range(128):
        path = path / "p"
        path.mkdir()
        (path / "f").write_bytes(str(n).encode())
    (path / "up").symlink_to("../../..")
    compare(root, "-Labl", "deep")
    compare(root, "-skl", "deep")
    compare(root, "-sbl", "deep")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        paths(Path(tmp))
        lists(Path(tmp))
        deep(Path(tmp))
        scales(Path(tmp))
        limits(Path(tmp))
    lab_cases()
    print("Verified GNU du traversal, links, depth, byte paths and errors")
