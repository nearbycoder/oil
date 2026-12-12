"""Build boundary-sized programs without checking megabytes of fixtures into git."""
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = 4 * 1024 * 1024
TOKENS = 1048576
IMAGE = 16 * 1024 * 1024
# The compiler registers each builtin as one token and one function.
BUILTINS = (ROOT / "oil.oil").read_bytes().count(b'builtin("')


def fixtures(directory):
    def source(name, data):
        path = directory / (name + ".oil")
        path.write_bytes(data)
        return path

    # 9 tokens for blob, 8 for bulk, 30 for main and one for EOF.
    # Use parentheses and a final semicolon to fill any remaining slots.
    loops, rest = divmod(TOKENS - BUILTINS - 48, 10)
    kit = source("kit", b"fn bulk()->unit{" + b"for i in range(0){};" * loops + b"}")
    seven = b"(" * (rest // 2) + b"7" + b")" * (rest // 2)
    program = (b"fn main()->unit needs{stdout}{bulk();print(" + seven +
               b");print(len(blob()))" + b";" * (rest % 2) + b"}")
    app = source("app", program)
    # Two separating newlines count against the combined input limit.
    size = SOURCE - kit.stat().st_size - len(program) - len(b'fn blob()->bytes{""}') - 2
    data = source("data", b'fn blob()->bytes{"' + b"a" * size + b'"}')
    short = source("short", b'fn blob()->bytes{""}')
    extra = source("more", program + b";")
    over = source("over", program + b" ")
    offset = sum(p.stat().st_size for p in (short, kit, extra)) + 2

    # Each run expands 32 handlers. Overflow the image before exhausting
    # either the token budget or the effect table.
    chain = b"and_then(" * 31 + b"defer(act,1)" + b",act)" * 31
    huge = source("huge", b"fn act(v:u64,s:bool)->result{ok(10)}"
                  b"fn main()->unit{let plan=" + chain + b";" +
                  b"if true{let x=run(plan,true);};" * 32000 + b"}")

    # Fill the descriptor table. These two names share a hash bucket.
    count = 16384 - BUILTINS - 1
    names = source("widgets", b"".join(
        f"fn widget{i:04d}()->u64{{{i}}}\n".encode() for i in range(count)
    ))
    gallery = source("gallery", b"fn main()->unit needs{stdout}{"
                     b"print(widget0018());print(widget0102());"
                     + f"print(widget{count-1}())}}".encode())
    duplicate = source("duplicate", b"fn widget0018()->unit{}")
    overflow = source("full", b"fn another()->unit{}")
    builds = [
        ([data, kit, app], f"7\n{size}\n".encode(), 6388608),
        ([names, gallery], f"18\n102\n{count-1}\n".encode(), 0),
    ]
    errors = [
        ([data, kit, over], f"invalid or oversized source {SOURCE}"),
        ([data, kit, app, short], f"combined source too large {SOURCE + 1}"),
        ([short, kit, extra], f"too many tokens {offset}"),
        ([huge], f"output too large {IMAGE}"),
        ([names, duplicate], "duplicate function"),
        ([names, gallery, overflow], "too many functions"),
    ]
    return builds, errors


def verify(directory, arch, emulator, builds, errors):
    compiler = [*emulator, ROOT / "seeds" / f"oil-linux-{arch}", "build"]
    for i, (sources, expected, minimum) in enumerate(builds):
        image = directory / f"app-{arch}-{i}"
        subprocess.run([*compiler, *sources, "-o", image], check=True, timeout=90)
        assert minimum < image.stat().st_size <= IMAGE
        if i == 0:
            checked = subprocess.check_output([*compiler[:-1], "check", "--json", *sources],
                                              timeout=90)
            report = json.loads(checked)
            assert report["sourceBytes"] == SOURCE, report
            assert report["tokens"] == TOKENS - BUILTINS - 1, report
            assert report["tokenSlots"] == TOKENS, report
            assert report["imageBytes"] == image.stat().st_size, report
        assert subprocess.check_output([*emulator, image], timeout=15) == expected
    for sources, error in errors:
        dest = directory / "invalid"
        result = subprocess.run([*compiler, *sources, "-o", dest],
                                capture_output=True, timeout=90)
        assert result.returncode == 2 and not dest.exists() and not result.stdout, result
        actual = result.stderr.decode().strip()
        assert actual == error or actual.rsplit(" ", 1)[0] == error, (error, actual)
    print(f"Verified source, token, function and executable limits on linux-{arch}")


if __name__ == "__main__":
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        cases = fixtures(directory)
        verify(directory, host, [], *cases)
        if host == "x64" and os.environ.get("QEMU_AARCH64"):
            verify(directory, "arm64", [os.environ["QEMU_AARCH64"]], *cases)
