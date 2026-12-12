"""Check bounded Oil frame readers against live nonblocking Linux pipes."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from cases import cases, script
from generics.verify import hosts
from targets.check_elf import check_elf

FLAGS = ("--must-use", "--strict-borrows")
LIBS = ("frames/frames", "tasks/tasks", "deadline/deadline", "deadline/clock",
        "schedule/schedule", "owned/table", "owned/owner", "tasks/scope", "schedule/scope",
        "deadline/tests/assert", "schedule/tests/check")
SOURCES = [BOOT / "lib" / (name + ".oil") for name in LIBS] + [HERE / "probe.oil"]


def run(*command):
    p = subprocess.run(command, cwd=BOOT.parent, timeout=30,
                       stdin=subprocess.DEVNULL, capture_output=True)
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


def receive(reader, size, until):
    data = bytearray()
    while len(data) < size:
        left = until - time.monotonic()
        if left <= 0 or not select.select([reader], [], [], left)[0]:
            raise TimeoutError(f"waiting for {size} bytes, got {data!r}")
        part = os.read(reader.fileno(), size - len(data))
        if not part:
            raise ValueError(f"early stdout EOF after {data!r}")
        data.extend(part)
    return bytes(data)


def clock_row(reader, before, until):
    row = b""
    for _ in range(80):
        row += receive(reader, 1, until)
        if row.endswith(b"\n"):
            break
    after = monotonic_ms()
    start, stop, now = map(int, row.split()[1:])
    if (row != f"clock {start} {stop} {now}\n".encode() or stop != start + 5
            or not before <= start < stop <= now <= after):
        raise ValueError(f"bad clock row within [{before}, {after}]: {row!r}")
    return row


def check(command, case, trace):
    args = [*command, case.mode, "exit" if case.status in (110, 125) else "resume"]
    counts = Counter()
    log = []
    r, w = os.pipe2(os.O_NONBLOCK)
    with os.fdopen(r, "rb", 0) as reader, os.fdopen(w, "wb", 0) as writer:
        until = time.monotonic() + 5
        before = monotonic_ms()
        with subprocess.Popen(args, stdin=reader, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, bufsize=0) as p:
            reader.close()
            try:
                for op, data in script(case):
                    if op == "write":
                        before = monotonic_ms()
                        if not 0 < len(data) <= 32 or writer.write(data) != len(data):
                            raise ValueError(f"invalid or short write {data!r}")
                    elif op == "close":
                        writer.close()
                    elif op == "clock":
                        data = clock_row(p.stdout, before, until)
                    elif op == "expect":
                        got = receive(p.stdout, len(data), until)
                        if got != data:
                            raise ValueError(f"expected {data!r}, received {got!r}")
                        counts[data.split(b" ", 1)[0]] += 1
                    else:
                        raise ValueError(op)
                    if trace:
                        log.append((op, data))
                # Malformed and terminal stop cases must exit with an open writer.
                p.wait(timeout=max(0, until - time.monotonic()))
                extra, error = p.stdout.read(256), p.stderr.read(256)
                if (p.returncode, extra, error) != (case.status, b"", b""):
                    raise ValueError(f"expected exit {case.status}, got {p.returncode}, "
                                     f"extra stdout {extra!r}, stderr {error!r}")
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                raise SystemExit(f"{args} {case.name}: {exc}") from exc
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()
    for op, data in log:
        print(case.name, op, data)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both seeds and executions")
    parser.add_argument("--trace", action="store_true", help="show each verified exchange")
    args = parser.parse_args()
    runners, targets = hosts()
    if "linux-x64" not in targets:
        parser.error("requires Linux x64 or ARM64")
    if args.both and len(runners) != 2:
        parser.error("set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    with tempfile.TemporaryDirectory() as tmp:
        images = build(Path(tmp), runners, targets)
        for target, runner in runners.items():
            totals = Counter()
            exits = Counter()
            for case in cases():
                totals.update(check([*runner, images[target]], case, args.trace))
                exits[case.status] += 1
            joins = sum(totals[key] for key in (b"success", b"failure", b"stopped"))
            print(f"{target} verified {sum(exits.values())} pipes, {joins} joins, "
                  f"{totals[b'stopped']} live stops and {totals[b'reject']} recoverable rejections")
            print("Exits " + ", ".join(f"{k}={v}" for k, v in sorted(exits.items())))
    if len(runners) == 2:
        print("Both seeds produced identical images and maps for each target.")
    else:
        print("Built both targets. Use --both with QEMU to require guest execution.")


if __name__ == "__main__":
    main()
