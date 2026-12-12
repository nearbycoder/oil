"""Compare the Oil filter with signed Python directions and network-order structs."""

import fcntl
import os
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time

COMMAND = sys.argv[1:]


def samples(*pairs):
    return b"".join(struct.pack(">Bh", *pair) for pair in pairs)


def frame(data):
    return struct.pack(">I", len(data)) + data


def predict(messages):
    held = [0] * 4
    replies = bytearray()
    for data in messages:
        if len(data) % 3:
            code, detail = 1, len(data)
        else:
            trial = held.copy()
            for detail, (axis, x) in enumerate(struct.iter_unpack(">Bh", data), 1):
                if axis >= 4:
                    code = 2
                    break
                if abs(x) > 1000:
                    code = 3
                    break
                sign = -1 if x < 0 else 1
                threshold = 401 if trial[axis] == sign else 600
                trial[axis] = sign if abs(x) >= threshold else 0
            else:
                code, detail, held = 0, 0, trial
        replies.extend(struct.pack(">IBB4b", 6, code, detail, *held))
    return bytes(replies)


def check(messages, tail=b"", error=""):
    expected = predict(messages)
    # Regular files fix the 31-byte read boundaries regardless of scheduling.
    with tempfile.TemporaryFile() as source:
        source.writelines(map(frame, messages))
        source.write(tail)
        source.seek(0)
        p = subprocess.run(COMMAND, stdin=source, capture_output=True, timeout=20)
    if (p.returncode, p.stderr) != (int(bool(error)), error.encode()):
        raise AssertionError((tail, p.returncode, p.stderr, error))
    if p.stdout != expected:
        for at in range(0, max(len(p.stdout), len(expected)), 10):
            actual, wanted = p.stdout[at:at+10], expected[at:at+10]
            if actual != wanted:
                raise AssertionError(("reply", at // 10, actual, wanted))


def transactions():
    check([])
    check([samples((0, 700), (3, -600)), samples((0, 0), (4, 900)),
           samples((0, 500), (3, -400)), b""])
    # Every valid position from each possible prior direction, plus both
    # signed endpoints. The first sample establishes the prior in this frame.
    positions = [-32768, *range(-1001, 1002), 32767]
    check([samples((1, prior), (1, x)) for prior in (-800, 0, 800) for x in positions])
    check([samples((axis, -700)) for axis in range(256)])
    check([bytes(n) for n in range(49)])
    check([b"\xff\x80\0!", samples((9, 32767)), samples((0, -1001), (5, 0)), b""])

    # 31 and 52 are coprime. Over 31 full frames every possible split in
    # the header or body falls on a read boundary at least once.
    check([samples(*[(i % 4, (n * 137 + i * 311) % 2001 - 1000) for i in range(16)])
           for n in range(31)])
    messages = []
    for bad in [(4, 0), (0, -1001)]:
        for index in range(16):
            change = [(i % 4, -750) for i in range(16)]
            change[index] = bad
            messages.extend([samples(*[(i, 700) for i in range(4)]), samples(*change),
                             samples(*[(i, 500) for i in range(4)])])
    check(messages)


def terminal_errors():
    full = samples(*[(i % 4, 800) for i in range(16)])
    prefix = [full, b"!", samples((0, -900))]
    message = frame(full)
    for cut in range(1, len(message)):
        missing = (4 if cut < 4 else len(message)) - cut
        check(prefix, message[:cut], f"truncated frame, missing bytes {missing}\n")
    for size in (49, 256, 65536, 1 << 24, 2**32 - 1):
        # Even a plausible next frame is unusable once framing is lost.
        check(prefix, struct.pack(">I", size) + message, f"payload too large {size}\n")
    for cut in range(1, 4):
        check([bytes(31 - 4 - cut)], struct.pack(">I", 49), "payload too large 49\n")


def live_pipe():
    messages = [samples((0, 800), (1, -600)), samples((0, 0), (1, 1001)),
                samples((0, 450)), b""]
    first = frame(messages[0])
    expected = predict(messages)
    with subprocess.Popen(COMMAND, stdin=-1, stdout=-1, stderr=-1, bufsize=0) as p:
        try:
            # Wait for the child to consume each byte before offering the next.
            deadline = time.monotonic() + 5
            for byte in first[:-1]:
                p.stdin.write(bytes([byte]))
                while fcntl.ioctl(p.stdin, termios.FIONREAD, bytes(4)) != bytes(4):
                    if time.monotonic() >= deadline or p.poll() is not None:
                        raise AssertionError("input stalled")
                    time.sleep(0.001)
                if select.select([p.stdout], [], [], 0)[0]:
                    raise AssertionError("reply for incomplete frame")
            # A single read can finish the split frame, reject a message,
            # accept the retry and answer a poll, all before EOF.
            p.stdin.write(first[-1:] + b"".join(map(frame, messages[1:])))
            reply = bytearray()
            while len(reply) < len(expected):
                if not select.select([p.stdout], [], [], 5)[0]:
                    raise AssertionError("missing reply before EOF")
                part = p.stdout.read(len(expected) - len(reply))
                if not part:
                    raise AssertionError("early exit")
                reply.extend(part)
            if reply != expected:
                raise AssertionError((reply, expected))
            p.stdin.write(struct.pack(">I", 49))
            if p.wait(timeout=5) != 1 or p.stdout.read() or p.stderr.read() != b"payload too large 49\n":
                raise AssertionError("oversize header must stop without waiting for the body")
        finally:
            if p.poll() is None:
                p.kill()


def io_errors():
    directory = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
    try:
        p = subprocess.run(COMMAND, stdin=directory, capture_output=True, timeout=5)
        if (p.returncode, p.stdout, p.stderr) != (2, b"", b"stdin error 21\n"):
            raise AssertionError(p)
    finally:
        os.close(directory)
    if os.path.exists("/dev/full"):
        with open("/dev/full", "wb") as full:
            p = subprocess.run(COMMAND, input=frame(b""), stdout=full, stderr=-1, timeout=5)
            if (p.returncode, p.stderr) != (2, b"stdout error 28\n"):
                raise AssertionError(p)


if __name__ == "__main__":
    transactions()
    terminal_errors()
    live_pipe()
    io_errors()
