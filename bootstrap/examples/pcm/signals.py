"""Check a freestanding PCM filter against Python integers and little-endian bytes."""
import itertools
import os
import select
import struct
import subprocess
import sys


COMMAND = sys.argv[1:]
stereo = struct.Struct("<hh")
mono = struct.Struct("<h")


def reference(left, right, a, b):
    total = left * a + right * b
    # Python // rounds down. Oil divides toward zero, even just below zero.
    magnitude = abs(total) // 64
    return min(32767, max(-32768, -magnitude if total < 0 else magnitude))


def check(data, expected, *args, status=0, error=b""):
    command = COMMAND + list(map(str, args))
    p = subprocess.run(command, input=data, capture_output=True, timeout=15)
    if p.returncode != status or p.stderr != error:
        raise AssertionError((command, p.returncode, p.stderr, status, error))
    if p.stdout != expected:
        pairs = itertools.zip_longest(p.stdout, expected)
        frame = next(i // 2 for i, (a, b) in enumerate(pairs) if a != b)
        sample = slice(2 * frame, 2 * frame + 2)
        raise AssertionError((command, "frame", frame, "got", p.stdout[sample], "want", expected[sample]))


def signals():
    check(b"", b"")
    # Unity on either input must preserve every possible sample, in order.
    ramp = range(-32768, 32768)
    data = b"".join(stereo.pack(x, -1 - x) for x in ramp)
    check(data, b"".join(map(mono.pack, ramp)), 64, 0)
    check(data, b"".join(map(mono.pack, reversed(ramp))), 0, 64)
    check(data, bytes(2 * len(ramp)))  # (-1) / 2 rounds to zero

    # Impulses, silence, same/opposite phase, then all pairs of edge values.
    edge = [-32768, -32767, -257, -256, -65, -64, -63, -1, 0, 1,
            63, 64, 65, 255, 256, 32766, 32767]
    frames = [(0, 0), (32767, 0), (0, 0), (0, -32768), (0, 0)]
    frames += [(x, x) for x in edge] + [(x, -x) for x in edge if x != -32768]
    frames += list(itertools.product(edge, repeat=2))
    # Two triangle waves a quarter cycle apart span multiple read blocks.
    rise = list(range(-30000, 30001, 1000))
    wave = rise + rise[-2:0:-1]
    frames += [(wave[i % 120], wave[(i + 30) % 120]) for i in range(2049)]
    data = b"".join(stereo.pack(*frame) for frame in frames)
    for gains in [(), (0, 0), (64, 64), (64, -64), (-128, -128), (127, 127), (-128, 127), (37, -19)]:
        a, b = gains or (32, 32)
        expected = b"".join(mono.pack(reference(left, right, a, b)) for left, right in frames)
        check(data, expected, *gains)


def split_frames():
    # One atomic pipe write includes a full frame and part of the next.
    # Wait for the first output before completing the second frame.
    for split in (1, 2, 3):
        first = stereo.pack(-32768, 1)
        second = stereo.pack(12345, -23456)
        prefix = first + second[:split]
        check(prefix, mono.pack(-16383), status=1,
              error=f"incomplete frame, bytes received {split}\n".encode())
        with subprocess.Popen(COMMAND, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, bufsize=0) as p:
            try:
                p.stdin.write(prefix)
                if not select.select([p.stdout], [], [], 5)[0] or p.stdout.read(2) != mono.pack(-16383):
                    raise AssertionError(("no complete first sample", split))
                out, err = p.communicate(second[split:], timeout=5)
                if p.returncode or err or out != mono.pack(-5555):
                    raise AssertionError((split, p.returncode, out, err))
            finally:
                if p.poll() is None:
                    p.kill()


def errors():
    check(b"", b"", 64, status=2, error=b"usage: pcm [LEFT RIGHT]\n")
    for bad in ("", "-", "-129", "128", "256", "0000", "+1", "1x", " 1"):
        check(stereo.pack(1, 1), b"", bad, 0, status=2, error=b"invalid gain for channel 1\n")
    check(b"", b"", 0, -129, status=2, error=b"invalid gain for channel 2\n")
    check(stereo.pack(-7, 5), mono.pack(-7), "064", "-0")
    directory = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
    try:
        p = subprocess.run(COMMAND, stdin=directory, capture_output=True, timeout=5)
        if p.returncode != 2 or p.stdout or p.stderr != b"stdin error 21\n":
            raise AssertionError(p)
    finally:
        os.close(directory)
    if os.path.exists("/dev/full"):
        with open("/dev/full", "wb") as full:
            p = subprocess.run(COMMAND, input=stereo.pack(0, 0), stdout=full,
                               stderr=subprocess.PIPE, timeout=5)
            if p.returncode != 2 or p.stderr != b"stdout error 28\n":
                raise AssertionError(p)


if __name__ == "__main__":
    signals()
    split_frames()
    errors()
