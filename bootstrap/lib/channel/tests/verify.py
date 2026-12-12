"""Build both Linux targets and cross-check the framed checksum pipeline."""

import json
import os
import platform
import random
import struct
import subprocess
import sys
import zlib
from pathlib import Path

HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for cpu, key in (("x64", "QEMU_X86_64"), ("arm64", "QEMU_AARCH64")):
    if cpu != HOST and os.environ.get(key):
        RUNNERS[cpu] = [os.environ[key]]
TMP = Path(sys.argv[1])


def compiler(cpu):
    return [*RUNNERS[cpu], f"../../seeds/oil-linux-{cpu}"]


def programs(name, *sources):
    for target in ("x64", "arm64"):
        reference = None
        for cpu in RUNNERS:
            image = TMP / f"{name}-{cpu}-{target}"
            subprocess.run(
                [*compiler(cpu), "build", "channel.oil", *sources,
                 "-o", image, "--target", f"linux-{target}"],
                check=True, timeout=30,
            )
            if reference is None:
                reference = image
            elif image.read_bytes() != reference.read_bytes():
                raise AssertionError(f"{name} differs across seeds for {target}")
        if target in RUNNERS:
            yield [*RUNNERS[target], reference]


def run(cmd, data=b"", output=b"", error=b""):
    got = subprocess.run(cmd, input=data, capture_output=True, timeout=30)
    if (got.returncode, got.stdout, got.stderr) != (2 if error else 0, output, error):
        raise AssertionError((cmd, got.returncode, got.stdout[:100], got.stderr))


def diagnostics():
    bad = TMP / "caller.oil"
    for body, expected in (
        ("fn main()->unit{let v=channel_try_send(0,0,1);}", "missing effect"),
        ("fn main()->unit needs{native}{let v=channel_len(channel_new(0,1,2));}",
         "invalid arguments"),
    ):
        bad.write_text(body)
        for cpu in RUNNERS:
            p = subprocess.run([*compiler(cpu), "check", "--json", "channel.oil", bad],
                               capture_output=True, timeout=30)
            problem = json.loads(p.stdout)["diagnostics"][0]
            if p.returncode != 2 or problem["message"] != expected or problem["file"] != str(bad):
                raise AssertionError((cpu, expected, p))


def frame(payload):
    return struct.pack(">I", len(payload)) + payload


def pipeline(cmd):
    run(cmd)
    rng = random.Random(327)
    # Force both slot and byte backpressure, including a split payload.
    jobs = [b"", b"\0\xff\x80"] * 7
    jobs += [rng.randbytes(n) for n in (4096, 4096, 4095, 1, 2, 4096)]
    jobs += [rng.randbytes(rng.randrange(4097)) for _ in range(128)]
    expected = b"".join(f"{zlib.crc32(job)}\n".encode() for job in jobs)
    run(cmd, b"".join(map(frame, jobs)), expected)

    # Cancel the pending batch. Only checksums already emitted may survive.
    for tail, kind in ((b"\0", b"truncated"), (frame(b"abc")[:-1], b"truncated"),
                       (struct.pack(">I", 4097), b"oversized")):
        run(cmd, frame(b"ok") + tail, error=kind + b" frame at byte 6\n")
        run(cmd, frame(b"") * 9 + tail, b"0\n" * 8, kind + b" frame at byte 36\n")


diagnostics()
for binary in programs("channel", "tests/check.oil", "tests/trace.oil"):
    run(binary)
for binary in programs("frame-crc", "../streams/page.oil", "../streams/input.oil",
                       "../streams/output.oil", "../streams/frames.oil",
                       "../codec/common.oil", "../codec/checksum.oil", "examples/frame-crc.oil"):
    pipeline(binary)
print("Channels and frame checksums passed on", ", ".join(RUNNERS))
