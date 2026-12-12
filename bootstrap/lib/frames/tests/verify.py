"""Check both Linux targets and compare the examples with independent wire bytes."""

import fcntl
import json
import os
import platform
import random
import select
import signal
import struct
import subprocess
import tempfile
import termios
import time
from pathlib import Path

FLAGS = ["--must-use", "--strict-borrows"]
TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}
HOST = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
GUEST, = TARGETS.keys() - {HOST}
RUNNERS = {HOST: []}
if os.environ.get(TARGETS[GUEST]):
    RUNNERS[GUEST] = [os.environ[TARGETS[GUEST]]]


def run(command, data=None, status=0, error=b"", *, stdin=None, stdout=subprocess.PIPE):
    got = subprocess.run(command, input=data, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE,
                         timeout=20)
    if (got.returncode, got.stderr) != (status, error):
        raise AssertionError((command, got.returncode, got.stderr, (got.stdout or b"")[:250], error))
    return got.stdout


def rejections(compiler, tmp):
    caller = tmp / "reject.oil"
    for body, message in [
        ("let r=frame_read(s,0,1);", "discarded result"),
        ("let r=frame_feed(s,0,packed_slice(9,1),0,1);", "discarded result"),
        ("let r=frame_finish(s,0,1);", "discarded result"),
        ("let r=frame_next(0,8,4);", "discarded result"),
        ("let r=frame_feed(s,0,s,0,1);", "cannot pass borrowed source to mutable parameter"),
        ("borrow b=s;let r=frame_feed(b,0,packed_slice(9,1),0,1);",
         "borrowed slice requires borrow parameter"),
        ("let r=frame_write(s,0,packed_slice(9,1),1);", "discarded result"),
        ("let r=frame_write(s,0,s,1);", "cannot pass borrowed source to mutable parameter"),
        ("borrow b=s;let r=frame_write_within(b,0,4,1,1);", "borrowed slice requires borrow parameter"),
    ]:
        caller.write_text("fn main()->unit needs{native,stdin}{let s=packed_slice(0,8);" + body + "}")
        output = run([*compiler, "check", *FLAGS, "--json", "frames.oil", "input.oil", caller],
                     status=2)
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


def lengths(program):
    empty = frame(b"")
    message = frame(b"\0\xffA")
    if run(program, b"") != b"":
        raise AssertionError("clean EOF produced a length")
    for tail in (message[:2], message[:-1]):
        error = f"truncated frame after bytes {len(tail)}\n".encode()
        if run(program, empty + tail, 2, error) != b"0\n":
            raise AssertionError("truncation lost the empty frame or published the partial one")
    if run(program, frame(bytes(4096)) + struct.pack(">I", 4097), 2,
           b"payload exceeds limit 4096\n") != b"4096\n":
        raise AssertionError("wrong length at the payload limit")

    # Force short reads and require delivery while the writer is still open.
    with subprocess.Popen(program, stdin=-1, stdout=-1, stderr=-1, bufsize=0) as p:
        try:
            deadline = time.monotonic() + 5
            for byte in message + empty:
                p.stdin.write(bytes([byte]))
                while fcntl.ioctl(p.stdin, termios.FIONREAD, bytes(4)) != bytes(4):
                    if p.poll() is not None or time.monotonic() >= deadline:
                        raise AssertionError("short read stalled")
                    time.sleep(0.001)
            for byte in b"3\n0\n":
                if not select.select([p.stdout], [], [], 5)[0] or p.stdout.read(1) != bytes([byte]):
                    raise AssertionError("wrong or missing length before EOF")
            if p.communicate(timeout=5) != (b"", b"") or p.returncode != 0:
                raise AssertionError("unexpected result at EOF")
        finally:
            if p.poll() is None:
                p.kill()

    # The same partial payload on an open nonblocking pipe gives EAGAIN.
    reader, writer = os.pipe2(os.O_NONBLOCK)
    try:
        os.write(writer, empty + message[:-1])
        if run(program, stdin=reader, status=2, error=b"frame input error 11\n") != b"0\n":
            raise AssertionError("wrong output on EAGAIN")
    finally:
        os.close(reader)
        os.close(writer)

    reader, writer = os.pipe()
    os.close(reader)
    try:
        run(program, empty, stdout=writer, status=-signal.SIGPIPE)
    finally:
        os.close(writer)
    with open("/dev/full", "wb") as full:
        run(program, empty, stdout=full, status=2)


def verify(tmp):
    images = {}
    for cpu, runner in RUNNERS.items():
        compiler = [*runner, f"../../seeds/oil-{cpu}"]
        rejections(compiler, tmp)
        for sources in (
            ("tests/contracts.oil",),
            ("examples/clip.oil",),
            ("examples/echo.oil",),
            ("input.oil", "tests/retry.oil"),
            ("input.oil", "examples/lengths.oil"),
        ):
            args = [*FLAGS, "frames.oil", *sources]
            source = sources[-1]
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
        payload = b"\x00\xffA\x80"
        if run([*runner, images[target, "retry"]], frame(payload) + frame(b"")) != payload:
            raise AssertionError("wrong payload after retry")
        lengths([*runner, images[target, "lengths"]])
        print(f"{target} passed frame contracts, strict diagnostics, stream and pipe tests.")
    if GUEST in RUNNERS:
        print("Both seeds emitted identical images per target.")
    else:
        print(f"Built {GUEST}. Set {TARGETS[GUEST]} to execute it and compare seeds.")


with tempfile.TemporaryDirectory() as directory:
    verify(Path(directory))
