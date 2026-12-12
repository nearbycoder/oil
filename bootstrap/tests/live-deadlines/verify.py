"""Check scoped job outcomes at fixed ticks and Linux monotonic deadlines."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import hosts
from targets.check_elf import check_elf

FLAGS = ("--must-use", "--strict-borrows")
LIBS = ("tasks/tasks", "deadline/deadline", "deadline/clock", "schedule/schedule",
        "owned/table", "owned/owner", "tasks/scope", "schedule/scope",
        "deadline/tests/assert", "schedule/tests/check")
SOURCES = [BOOT / "lib" / (name + ".oil") for name in LIBS] + [HERE / "probe.oil"]
PAIRS = (("success", "timeout"), ("failure", "cancel"),
         ("timeout", "success"), ("cancel", "failure"))


def run(*command):
    try:
        proc = subprocess.run(command, cwd=BOOT.parent, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise SystemExit(f"30 s hang guard expired for {command}\n{exc.stdout!r}") from exc
    if proc.returncode or proc.stderr:
        raise SystemExit(f"{command} exited {proc.returncode}\n{proc.stdout!r}\n{proc.stderr!r}")
    return proc.stdout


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
        if not report["ok"] or report["diagnostics"]:
            raise SystemExit(str(report))
        for target in targets:
            exe = folder / f"{host}-{target}"
            source_map = exe.with_suffix(".map")
            run(*compiler, "build", *FLAGS, "--map", source_map, *SOURCES, "-o", exe,
                "--target", target)
            image = exe.read_bytes()
            check_elf(image, target)
            if not source_map.stat().st_size:
                raise SystemExit(f"empty map for {target}")
            if target in images:
                prior = images[target]
                if (image != prior.read_bytes()
                        or source_map.read_bytes() != prior.with_suffix(".map").read_bytes()):
                    raise SystemExit(f"mismatched builds for {target}")
            else:
                images[target] = exe
    return images


def monotonic_ms():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1_000_000


def verify(command, mode, first, peer, reader):
    # Bracket the entire Oil process, including QEMU startup. Only compare
    # ticks from the same Linux clock. Never bound scheduling latency here.
    live = mode == "live"
    before = monotonic_ms() if live else 1000
    output = run(*command, mode, first, peer, reader)
    after = monotonic_ms() if live else 1010
    lines = output.splitlines(keepends=True)
    final = b"blocked\n" if reader == "held" else b"drained\n"
    if len(lines) != 3 or lines[2] != final:
        raise SystemExit(f"unexpected completion for {mode} {first} {peer} {reader}: {output!r}")
    for index, kind in enumerate((first, peer)):
        wanted = {"success": f"success={41 + index}", "failure": "failure=5",
                  "timeout": "stopped=110", "cancel": "stopped=125"}[kind]
        row = lines[index]
        try:
            start, stop, now = map(int, row.split()[:3])
        except ValueError:
            raise SystemExit(f"invalid clock samples for {kind}: {row!r}")
        if (row != f"{start} {stop} {now} {wanted}\n".encode() or stop != start + 5
                or not before <= start < stop <= now <= after):
            raise SystemExit(f"{mode} {first} {peer} {reader} expected {wanted} and "
                             f"a 5 ms cutoff within [{before}, {after}], got {row!r}")
        before = now
    return output.decode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both Linux seeds and executions")
    parser.add_argument("--control-only", action="store_true", help="run only the fixed-tick cases")
    parser.add_argument("--trace", action="store_true", help="show ticks and outcomes for every case")
    args = parser.parse_args()
    runners, targets = hosts()
    if "linux-x64" not in targets:
        parser.error("requires Linux x64 or ARM64")
    if args.both and len(runners) != 2:
        parser.error("set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    modes = ("control",) if args.control_only else ("control", "live")
    with tempfile.TemporaryDirectory() as tmp:
        images = build(Path(tmp), runners, targets)
        for target, runner in runners.items():
            for mode in modes:
                for first, peer in PAIRS:
                    for reader in ("held", "late"):
                        output = verify([*runner, images[target]], mode, first, peer, reader)
                        if args.trace:
                            print(target, mode, first, peer, reader)
                            print(output, end="")
                n = len(PAIRS)
                print(f"{target} {mode} verified {2*n} traces, {4*n} outcomes, {3*n} joins, "
                      f"{n} blocked owners and {n} complete refills")
    if len(runners) == 2:
        print("Both seeds produced identical images and maps for each target.")
    else:
        print("Built both targets. Use --both with QEMU to require guest execution.")


if __name__ == "__main__":
    main()
