"""Independently compare Oil output to Python's strict UTF-8 codec."""
import os
import platform
import random
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SEEDS = HERE.parents[1] / "seeds"


def check_program(folder, name, libraries, executions):
    sources = [HERE / f"{lib}.oil" for lib in libraries]
    sources.append(HERE / "tests" / f"{name}.oil")
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    for target, var in (("x64", "QEMU_X86_64"), ("arm64", "QEMU_AARCH64")):
        if target != host and os.environ.get(var):
            runners[target] = [os.environ[var]]
    images = {}
    for machine, runner in runners.items():
        seed = [*runner, SEEDS / f"oil-linux-{machine}"]
        for target in ("x64", "arm64"):
            out = folder / f"{name}-{machine}-{target}"
            subprocess.run([*seed, "build", *sources, "-o", out,
                            "--target", "linux-" + target], timeout=30, check=True)
            image = out.read_bytes()
            assert images.setdefault(target, image) == image, (machine, target, name)
            if machine == target:
                for args, expected in executions:
                    got = subprocess.run([*runner, out, *args], capture_output=True, timeout=90)
                    assert got.returncode == 0 and not got.stderr, (machine, name, got.stderr)
                    if got.stdout != expected:
                        mismatch = next((i for i, pair in enumerate(zip(got.stdout, expected))
                                         if pair[0] != pair[1]), min(len(expected), len(got.stdout)))
                        raise AssertionError((machine, name, mismatch,
                                              got.stdout[mismatch:mismatch+8], expected[mismatch:mismatch+8]))
                print(f"{name} verified on linux-{machine}")


def inputs():
    yield b""
    for value in range(256):
        yield bytes([value])
        for tail in range(256):
            yield bytes([value, tail])
    # Leading bytes over every possible second byte. Exercise all last
    # positions, valid prefixes, short spans and a second malformed scalar.
    prefix = "Aé雪🙂".encode()
    for leader in (0xc0, 0xc1, 0xc2, 0xdf, 0xe0, 0xe1, 0xed, 0xef,
                   0xf0, 0xf1, 0xf4, 0xf5):
        for value in range(256):
            for i in range(1, 4):
                buf = bytearray([leader, 0x90, 0x80, 0x80])
                buf[i] = value
                yield prefix + buf[:i+1]
                yield prefix + buf + b"\xff"
    # A valid multibyte prefix with every possible individual trailing byte.
    for start in (b"\xc2", b"\xe0\xa0", b"\xed\x9f", b"\xf0\x90\x80", b"\xf4\x8f\xbf"):
        for value in range(256):
            yield prefix + start + bytes([value])
    for size in range(128):
        yield b"x" * size
        yield b"\x00" * size
    rng = random.Random(0x3629)
    for _ in range(12000):
        yield prefix * rng.randrange(4) + rng.randbytes(rng.randrange(24))
        # Noncharacters, marks and a NUL are all valid Unicode scalars.
        yield "".join(chr(rng.choice((0, 32, 769, 0xfffe, 0x10ffff, 0xe000, 0x1f642)))
                      for _ in range(rng.randrange(20))).encode()


def validation_fixture(folder):
    records = bytearray()
    answers = bytearray()
    for raw in inputs():
        assert len(raw) <= 127
        records.append(len(raw))
        records.extend(raw)
        try:
            answers.append(len(raw.decode("utf-8", "strict")))
        except UnicodeDecodeError as error:
            answers.append(128 + error.start)
    assert len(records) < 4190206
    path = folder / "validation.bin"
    path.write_bytes(records)
    return [path], answers


def position_fixture(folder):
    raw = bytearray()
    rng = random.Random(364)
    samples = ["", "\x00", "x" * 255, "e\u0301", "家族👨‍👩‍👦", "\u200fשלום",
               "Aé雪🙂", "A\x00é雪🙂", "a" * 253 + "ß", "🌙" * 63 + "雪"]
    alphabet = [chr(i) for i in (1, 127, 128, 255, 768, 2047, 2048, 0xd7ff, 0xe000,
                                 0xfeff, 0xffff, 0x10000, 0x10ffff)]
    for _ in range(200):
        samples.append("".join(rng.choices(alphabet, k=rng.randrange(19))))
    for text in samples:
        encoded = text.encode()
        raw.extend((len(encoded), len(text)))
        raw.extend(encoded)
        for i, char in enumerate(text):
            raw.append(len(text[:i].encode()))
            raw.extend(ord(char).to_bytes(3, "little"))
        raw.append(len(encoded))
    path = folder / "positions.bin"
    path.write_bytes(raw)
    return path, sum(1 + len(text.encode()) for text in samples)


def main():
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        scalars = "".join(chr(c) for c in range(0x110000) if not 0xd800 <= c <= 0xdfff)
        check_program(folder, "codec", ["codec"], [([], scalars.encode())])
        print(f"Compared all {len(scalars):,} scalar encodings and round trips")
        args, answers = validation_fixture(folder)
        check_program(folder, "validation", ["codec", "validate"], [(args, answers)])
        print(f"Checked scalar counts and first errors in {len(answers):,} spans")
        path, positions = position_fixture(folder)
        check_program(folder, "index", ["codec", "validate", "index"], [([path], b"")])
        print(f"Checked conversion and navigation at {positions:,} byte positions")


if __name__ == "__main__":
    main()
