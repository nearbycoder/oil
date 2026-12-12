"""Compare bounded Linux frame readers against independent fragment schedules."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from cases import TIE, cases, examples, expected
from generics.verify import hosts
from targets.check_elf import check_elf

FLAGS = ("--must-use", "--strict-borrows")
LIBS = ("ascii", "parse_u64", "frames/frames", "tasks/tasks", "deadline/deadline",
        "deadline/clock", "schedule/schedule", "owned/table", "owned/owner",
        "tasks/scope", "schedule/scope", "deadline/tests/assert", "schedule/tests/check")
SOURCES = [BOOT / "lib" / (name + ".oil") for name in LIBS] + [HERE / "probe.oil"]


def run(*command, timeout=30):
    try:
        p = subprocess.run(command, cwd=BOOT.parent, timeout=timeout,
                           stdin=subprocess.DEVNULL, capture_output=True)
    except subprocess.TimeoutExpired as exc:
        raise SystemExit(f"{timeout}s timeout for {command}\n{exc.stdout!r}") from exc
    if p.returncode or p.stderr:
        raise SystemExit(f"{command} exited {p.returncode}\n{p.stdout!r}\n{p.stderr!r}")
    return p.stdout


def build(folder, runners, targets):
    hashes = {name: digest for digest, name in
              (line.split() for line in (BOOT / "SHA256SUMS").read_text().splitlines())}
    images = {}
    for host, runner in runners.items():
        name = f"seeds/oil-{host}"
        seed = BOOT / name
        if sha256(seed.read_bytes()).hexdigest() != hashes[name]:
            raise SystemExit(f"seed hash mismatch for {seed}")
        compiler = [*runner, seed]
        report = json.loads(run(*compiler, "check", "--json", "--all", *FLAGS, *SOURCES))
        if report["schema"] != "oil.check.v1" or not report["ok"] or report["diagnostics"]:
            raise SystemExit(str(report))
        for target in targets:
            exe = folder / f"{host}-{target}"
            source_map = exe.with_suffix(".map")
            run(*compiler, "build", *FLAGS, "--map", source_map, *SOURCES,
                "-o", exe, "--target", target)
            image = exe.read_bytes()
            check_elf(image, target)
            prior = images.setdefault(target, exe)
            if (not source_map.stat().st_size or image != prior.read_bytes()
                    or source_map.read_bytes() != prior.with_suffix(".map").read_bytes()):
                raise SystemExit(f"empty map or inconsistent builds for {target}")
    return images


def monotonic_ms():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1_000_000


def check(command, case, live, trace):
    mode = "live" if live else "control"
    args = [mode, *case.arguments()]
    before = monotonic_ms() if live else None
    actual = run(*command, *args, timeout=5)
    clock = None
    if live:
        after = monotonic_ms()
        try:
            line, = (line for line in actual.splitlines() if line.startswith(b"clock "))
            start, stop, sample = map(int, line.split()[1:])
        except ValueError as exc:
            raise SystemExit(f"missing or invalid clock row in {actual!r}") from exc
        if stop != start + case.expiry or not before <= start < stop <= sample <= after:
            raise SystemExit(f"invalid cutoff or sample outside [{before}, {after}]: {line!r}")
        clock = start, stop, sample
    wanted = expected(case, clock)
    if actual != wanted:
        raise SystemExit(f"{case.name} {args}\nexpected {wanted!r}\nreceived {actual!r}")
    if trace:
        print(f"{mode} {case.name}")
        print(actual.decode("ascii"), end="")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both seeds and executions")
    parser.add_argument("--control-only", action="store_true", help="skip the live clock")
    parser.add_argument("--trace", action="store_true", help="print the verified probe output")
    args = parser.parse_args()
    runners, targets = hosts()
    if "linux-x64" not in targets:
        parser.error("requires Linux x64 or ARM64")
    if args.both and len(runners) != 2:
        parser.error("set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    sample = b"".join(f"control {c.name}\n".encode() + expected(c) for c in examples())
    if sample != (HERE / "expected.txt").read_bytes():
        raise SystemExit("the reference decoder disagrees with expected.txt")
    with tempfile.TemporaryDirectory() as tmp:
        images = build(Path(tmp), runners, targets)
        for target, runner in runners.items():
            command = [*runner, images[target]]
            counts = Counter()
            for case in cases():
                check(command, case, False, args.trace)
                counts[case.first] += 1
            n = sum(counts.values())
            print(f"{target} verified {n} controls, {n * 2} joins and {n} refills")
            print("First jobs by outcome " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
            if not args.control_only:
                check(command, TIE, True, args.trace)
                print(f"{target} verified live timeout, prefix recovery and 2 joins")
    if len(runners) == 2:
        print("Both seeds produced identical images and maps for each target.")
    else:
        print("Built both targets. Use --both with QEMU to require guest execution.")


if __name__ == "__main__":
    main()
