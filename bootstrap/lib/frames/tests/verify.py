"""Check both Linux targets and compare the examples with independent wire bytes."""

import json
import os
import platform
import random
import struct
import subprocess
import tempfile
from pathlib import Path

FLAGS = ["--must-use", "--strict-borrows"]
TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}
HOST = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
GUEST, = TARGETS.keys() - {HOST}
RUNNERS = {HOST: []}
if os.environ.get(TARGETS[GUEST]):
    RUNNERS[GUEST] = [os.environ[TARGETS[GUEST]]]


def run(command, data=None, status=0, error=b"", *, stdin=None):
    got = subprocess.run(command, input=data, stdin=stdin, capture_output=True, timeout=20)
    if (got.returncode, got.stderr) != (status, error):
        raise AssertionError((command, got.returncode, got.stderr, got.stdout[:250], error))
    return got.stdout


def rejections(compiler, tmp):
    caller = tmp / "reject.oil"
    for body, message in [
        ("let r=frame_read(s,0,1);", "discarded result"),
        ("let r=frame_feed(s,0,packed_slice(9,1),0,1);", "discarded result"),
        ("let r=frame_finish(s,0,1);", "discarded result"),
        ("let r=frame_feed(s,0,s,0,1);", "cannot pass borrowed source to mutable parameter"),
        ("borrow b=s;let r=frame_feed(b,0,packed_slice(9,1),0,1);",
         "borrowed slice requires borrow parameter"),
        ("let r=frame_write(s,0,packed_slice(9,1),1);", "discarded result"),
        ("let r=frame_write(s,0,s,1);", "cannot pass borrowed source to mutable parameter"),
        ("borrow b=s;let r=frame_write_within(b,0,4,1,1);", "borrowed slice requires borrow parameter"),
    ]:
        caller.write_text("fn main()->unit needs{native}{let s=packed_slice(0,8);" + body + "}")
        output = run([*compiler, "check", *FLAGS, "--json", "frames.oil", caller], status=2)
        issue, = json.loads(output)["diagnostics"]
        if issue["file"] != str(caller) or not issue["message"].startswith(message):
            raise AssertionError((body, issue))


def frame(payload):
    return struct.pack(">I", len(payload)) + payload


def exercise(program, chunk, keep):
    def check(data, expected, error=b""):
        actual = run(program, data, 2 if error else 0, error)
        if actual != expected:
            raise AssertionError((program, len(data), actual[:64], expected[:64]))

    check(b"", b"")
    empties = frame(b"") * 2049
    check(empties, empties)
    # Regular files make the first read deterministic. Split
    # the second message at every header byte and inside its payload.
    rng = random.Random(435)
    sizes = {0, 1, 2, 3, 4, 5, 8, 9, 255, 256, 257, 4092, 4093, 4094, 4095, 4096}
    for size in sorted(sizes | {chunk - 4 - cut for cut in range(6)}):
        pair = [rng.randbytes(size), rng.randbytes(4096)]
        with tempfile.TemporaryFile() as stream:
            stream.write(b"".join(map(frame, pair)))
            stream.seek(0)
            if run(program, stdin=stream) != b"".join(frame(p[:keep]) for p in pair):
                raise AssertionError(("split after first message of size", size))

    payloads = [b"", bytes(range(256)), b"\xff\0\x80", b""] + [
        rng.randbytes(rng.randrange(4097)) for _ in range(512)
    ]
    check(b"".join(map(frame, payloads)), b"".join(frame(p[:keep]) for p in payloads))

    # Earlier frames survive an error. No output belongs to the bad frame.
    good = frame(b"\x00\xff") + frame(b"")
    message = frame(bytes(range(17)))
    for cut in range(1, len(message)):
        missing = (4 if cut < 4 else len(message)) - cut
        check(good + message[:cut], good, f"truncated frame, missing bytes {missing}\n".encode())
    for length in [4097, 65536, 1 << 24, 1 << 31, (1 << 32) - 1]:
        check(good + struct.pack(">I", length), good, f"frame exceeds limit {length}\n".encode())


def verify(tmp):
    images = {}
    for cpu, runner in RUNNERS.items():
        compiler = [*runner, f"../../seeds/oil-{cpu}"]
        rejections(compiler, tmp)
        for source in ("tests/contracts.oil", "examples/clip.oil", "examples/echo.oil"):
            args = [*FLAGS, "frames.oil", source]
            run([*compiler, "check", *args])
            for target in TARGETS:
                name = Path(source).stem
                image = tmp / f"{name}-{target}-from-{cpu}"
                run([*compiler, "build", *args, "-o", image, "--target", target])
                original = images.setdefault((target, name), image)
                if original.read_bytes() != image.read_bytes():
                    raise AssertionError((target, source, "different images from Linux seeds"))

    for target, runner in RUNNERS.items():
        if run([*runner, images[target, "contracts"]]):
            raise AssertionError("unexpected contract test output")
        exercise([*runner, images[target, "clip"]], chunk=4100, keep=8)
        exercise([*runner, images[target, "echo"]], chunk=257, keep=4096)
        print(f"{target} passed frame contracts, strict diagnostics and binary stream tests.")
    if GUEST in RUNNERS:
        print("Both seeds emitted identical images per target.")
    else:
        print(f"Built {GUEST}. Set {TARGETS[GUEST]} to execute it and compare seeds.")


with tempfile.TemporaryDirectory() as directory:
    verify(Path(directory))
