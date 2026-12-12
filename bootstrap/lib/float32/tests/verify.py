"""Compile the pure library and probes with each available Linux seed."""
from itertools import islice
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

import oracle


TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}
FLAGS = ["--strict-borrows", "--must-use"]


def run(command, status=0):
    done = subprocess.run(command, capture_output=True, text=True, timeout=60)
    if done.returncode != status or done.stderr:
        raise AssertionError((command[:8], done.returncode, done.stderr, done.stdout[:300]))
    return done.stdout


def compare(command, cases, names, reference):
    count = 0
    mode = "pair" if names == oracle.PAIR else "single"
    while batch := list(islice(cases, 1024)):
        args = [str(x) for row in batch for x in row]
        lines = iter(run([*command, mode, *args]).splitlines())
        for row in batch:
            expected = reference(*row)
            if len(expected) != len(names):
                raise AssertionError("missing oracle field")
            for op, want in zip(names, expected):
                got = next(lines, None)
                if got != str(want):
                    bits = ", ".join(f"0x{x:08x}" for x in row)
                    raise AssertionError(f"f32_{op}({bits}) expected {want!r}, got {got!r}")
                count += 1
        if next(lines, None) is not None:
            raise AssertionError("extra probe output")
    return count


def verify(folder, runners):
    integers = list(oracle.integers())
    generated = folder / "integers.oil"
    calls = [f"print(f32_{op}({x}));" for op, x in integers]
    generated.write_text("fn main() -> unit needs { stdout } {\n" + "\n".join(calls) + "\n}\n")
    invalid = folder / "wide.oil"
    invalid.write_text("fn main() -> unit { let bad = f32_add(4294967296, 0); }\n")
    sources = {"example": "example.oil", "boundaries": "tests/boundaries.oil",
               "probe": "tests/probe.oil", "integers": generated}
    images = {}
    for host, runner in runners.items():
        seed = [*runner, f"../../seeds/oil-{host}"]
        diagnostic = json.loads(run([*seed, "check", "--json", *FLAGS,
                                     "float32.oil", invalid], 2))["diagnostics"]
        if len(diagnostic) != 1 or diagnostic[0]["message"] != "argument outside declared range":
            raise AssertionError(diagnostic)
        for name, source in sources.items():
            args = [*FLAGS, "float32.oil", source]
            run([*seed, "check", *args])
            for target in TARGETS:
                output = folder / f"{host}-{name}-{target}"
                run([*seed, "build", *args, "-o", output, "--target", target])
                original = images.setdefault((name, target), output)
                if original != output and output.read_bytes() != original.read_bytes():
                    raise AssertionError(f"{name} differs between compilers for {target}")

    for target, runner in runners.items():
        print(f"Checking binary32 on {target}", flush=True)
        if run([*runner, images["example", target]]) != "1051372203\n1065353216\n-10\n":
            raise AssertionError("example output")
        if run([*runner, images["boundaries", target]]):
            raise AssertionError("unexpected boundary test output")
        results = run([*runner, images["integers", target]]).splitlines()
        if len(results) != len(integers):
            raise AssertionError("integer conversion count")
        for (op, n), got in zip(integers, results):
            want = oracle.nearest(n * oracle.ONE)
            if got != str(want):
                raise AssertionError(f"f32_{op}({n}) expected {want}, got {got}")
        probe = [*runner, images["probe", target]]
        binary = compare(probe, oracle.pairs(), oracle.PAIR, oracle.pair)
        unary = compare(probe, oracle.singles(), oracle.SINGLE, oracle.single)
        print(f"Passed boundaries, {binary:,} binary and {unary:,} unary checks, "
              f"{len(integers):,} integer inputs", flush=True)


def main():
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not host:
        raise SystemExit("Expected a Linux x64 or ARM64 host")
    runners = {host: []}
    guest = next(t for t in TARGETS if t != host)
    emulator = os.getenv(TARGETS[guest])
    if emulator:
        runners[guest] = [emulator]
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp), runners)
    if emulator:
        print("Both seeds produced identical executables for each target.")
    else:
        print(f"Built {guest}. Set {TARGETS[guest]} to compare seeds and run it.")


if __name__ == "__main__":
    main()
