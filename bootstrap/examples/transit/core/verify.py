#!/usr/bin/env python3
"""Build the transit CLI and compare each post-step hash against an independent model."""

import argparse
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from oracle import EDIT, HEADER, transcript
sys.path.pop(0)

BOOT = HERE.parents[2]
STRICT = ["--must-use", "--strict-borrows"]
FIXTURE = "836aa908e87032d5a9645c4b5ed67cad2f978c74b0d4a12818ef6b95ea90c38a"
TRACE = "74c258a618dbafbda442b25612db3e107529a44a20d117eeb7379a89539c0b5b"


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def encode(rows, seed=1):
    records = b"".join(EDIT.pack(i, *row, 0) for i, row in enumerate(rows, 1))
    return HEADER.pack(b"OTRP", 1, 16, seed, len(records) // 16) + records


def examples(folder, events):
    fixture = (events / "v1.bin").read_bytes()
    check(hashlib.sha256(fixture).hexdigest() == FIXTURE, "fixture bytes changed")
    # Starts late, moves an endpoint, changes dwell just before arrival and
    # during a wait, then replaces the route twice in a single tick.
    edits = [(2, 1, 0, 0, 0), (2, 1, 15, 0, 0), (2, 2, 7, 0, 15),
             (2, 3, 7, 4, 0), (9, 1, 15, 31, 23), (17, 3, 7, 2, 0),
             (18, 3, 7, 255, 0), (300, 2, 7, 15, 0), (300, 3, 7, 99, 0),
             (300, 2, 7, 0, 15), (336, 1, 0, 0, 0)]
    dense = encode((0, 1, i % 16, i % 32, i % 24) for i in range(65535))
    valid = {
        "fixture": fixture, "empty": encode([]), "edits": encode(edits),
        "sparse": encode([(65535, 1, 0, 31, 23)]), "dense": dense,
    }
    invalid = {
        "header": (fixture[:15], 1),
        "version": (fixture[:4] + b"\x02" + fixture[5:], 3),
        "partial": (fixture[:-1], 7), "trailing": (fixture + b"!", 8),
        "oversize": (dense + b"!", 8),
        "reserved": (fixture[:-1] + b"\x01", 10000 * 256 + 11),
        "gap": (fixture[:16] + b"\x02" + fixture[17:], 256 + 9),
        "order": (encode([(2, 1, 0, 0, 0), (1, 1, 1, 0, 0)]), 2 * 256 + 10),
        "missing-stop": (encode([(0, 2, 0, 1, 2)]), 256 + 15),
        "missing-route": (encode([(0, 3, 0, 1, 0)]), 256 + 17),
    }
    for name, data in valid.items():
        expected = transcript(data)
        (folder / (name + ".bin")).write_bytes(data)
        (folder / (name + ".txt")).write_bytes(expected)
    for name, (data, code) in invalid.items():
        (folder / (name + ".bin")).write_bytes(data)
        (folder / (name + ".txt")).write_text(f"err {code}\n")
    frozen = (folder / "fixture.txt").read_bytes()
    check(frozen.count(b"\n") == 9977 and hashlib.sha256(frozen).hexdigest() == TRACE,
          "oracle disagrees with the frozen v1 transcript")
    print(f"v1 seed 42, 10000 events, 9977 ticks, SHA-256 {TRACE}")
    return ["fixture", *invalid, *valid]


def compare(path, actual, expected):
    if actual == expected:
        return
    rows = actual.splitlines(keepends=True)
    wanted = expected.splitlines(keepends=True)
    tick = next((i for i, pair in enumerate(zip(rows, wanted)) if pair[0] != pair[1]),
                min(len(rows), len(wanted)))
    last = sum(1 for e in EDIT.iter_unpack(path.read_bytes()[16:]) if e[1] <= tick)
    raise AssertionError(f"{path.name} tick {tick} last ID {last}, "
                         f"expected {wanted[tick:tick+1]!r}, got {rows[tick:tick+1]!r}")


def exercise(work, name, run, cli, unit, cases):
    def invoke(exe, *args, status=0, error=None):
        proc = run(exe, *args)
        check(proc.returncode == status, (name, args, proc.returncode, proc.stderr))
        if status:
            check(not proc.stdout, (name, "partial output on failure", args))
        if error is not None:
            check(error in proc.stderr, (name, args, error, proc.stderr))
        return proc.stdout

    output = invoke(unit)
    check(output == b"end of transit tests\n", (name, "API tests", output))
    saved = work / (name + ".bin")
    check(not invoke(cli, "record", saved), "unexpected record output")
    invoke(cli, "record", saved, status=2)
    check(saved.read_bytes() == (work / "fixture.bin").read_bytes(), "record changed fixture")
    other = work / (name + "-other.bin")
    for bad in [("0", "1"), ("42", "65536"), ("-1", "1"), ("1", "1x")]:
        invoke(cli, "record", other, *bad, status=2)
        check(not other.exists(), "created an invalid recording")
    invoke(cli, "replay", other, status=2)
    invoke(cli, "record", other, "2147483646", "0")
    check(other.read_bytes() == encode([], 2147483646), "custom recording")
    check(not invoke(cli, "replay", other), "empty recording produced ticks")
    small = work / (name + "-small.bin")
    invoke(cli, "record", small, "7", "25")
    data = small.read_bytes()
    check(HEADER.unpack_from(data)[3:] == (7, 25), "custom seed and count")
    compare(small, invoke(cli, "replay", small), transcript(data))
    for case in cases:
        path = saved if case == "fixture" else work / (case + ".bin")
        expected = (work / (case + ".txt")).read_bytes()
        if expected.startswith(b"err "):
            error = (b"cannot read transit file 27\n" if case == "oversize"
                     else b"invalid transit file " + expected[4:])
            invoke(cli, "replay", path, status=2, error=error)
        else:
            compare(path, invoke(cli, "replay", path), expected)
    print(f"{name} executed, all hashes match")


def verify(work, events, seed, host):
    cases = examples(work, events)
    logic = [events / "events.oil", HERE / "sim.oil", HERE / "replay.oil"]
    sources = [logic[0], events / "fixture.oil", *logic[1:], HERE / "cli.oil"]
    unit = [*logic, HERE / "test.oil"]

    def command(*args):
        subprocess.run(args, check=True, timeout=60)

    def runner(prefix=(), env=None):
        def run(exe, *args):
            # Wine and native executables can both open simple relative names.
            params = [p.name if isinstance(p, Path) else p for p in args]
            return subprocess.run([*prefix, exe, *params], cwd=work, env=env,
                                  capture_output=True, timeout=60)
        return run

    def native(name, compiler, run, target=None, pe=False):
        flags = [] if pe else STRICT
        suffix = ["--target", target] if target else []
        print(name, compiler, "check --json" if pe else "check --json --all", *flags)
        print(name, compiler, "build", *flags, "SOURCES -o NEW", *suffix)
        binaries = []
        for label, files in (("cli", sources), ("test", unit)):
            out = work / (name + "-" + label + (".exe" if pe else ""))
            command(compiler, "check", "--json", *([] if pe else ["--all"]), *flags, *files)
            command(compiler, "build", *flags, *files, "-o", out, *suffix)
            binaries.append(out)
        if run is None:
            print(f"{name} cross-built only")
        else:
            exercise(work, name, run, *binaries, cases)

    native(host, seed, runner())
    if host == "macos-arm64":
        return

    def generator(target, files):
        out = work / ("oil-" + target)
        command(seed, "build", *(BOOT / "targets" / target / (f + ".oil")
                                 for f in files.split()), "-o", out)
        return out

    wasm = generator("wasm", "source binary compile")
    for mode, flags in [("standalone", []), ("runtime", ["--runtime"])]:
        binary = work / (mode + ".wasm")
        tests = work / (mode + "-test.wasm")
        print("Wasm", mode, wasm, "--locations", *flags)
        command(wasm, "--locations", *flags, *logic, HERE / "wasm.oil", "-o", binary)
        command(wasm, "--locations", *flags, *unit, "-o", tests)
        command("node", HERE / "check-wasm.mjs", binary, tests, *(work / n for n in cases))
        print(f"Wasm {mode} executed in Node, all hashes match")

    arch, cpu = ("arm64", "aarch64") if host == "linux-x64" else ("x64", "x86_64")
    qemu = os.getenv("QEMU_" + cpu.upper()) or shutil.which("qemu-" + cpu)
    native("linux-" + arch, seed, runner([qemu]) if qemu else None, "linux-" + arch)

    mac = BOOT / "targets/macos"
    command(mac / "rebuild.sh", work / "mac")
    check((work / "mac/oil-macos").read_bytes() == (BOOT / "seeds/oil-macos-arm64").read_bytes(),
          "macOS compiler did not reproduce its seed")
    harness = None
    if host == "linux-arm64" or qemu:
        sys.path.insert(0, str(mac))
        from verify_shared import execute
        sys.path.pop(0)

        def harness(exe, *args):
            return execute(work, [] if host == "linux-arm64" else [qemu],
                           exe.read_bytes(), args=args)

    native("macos-arm64-linux-harness", work / "mac/oil-cross", harness)

    pe = generator("windows", "source expressions statements pe x64 main")
    wine = os.getenv("WINE") or shutil.which("wine")
    env = dict(os.environ, WINEPREFIX=str(work / "wine"), WINEDEBUG="-all",
               WINEDLLOVERRIDES="winemenubuilder.exe,mscoree,mshtml=")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    try:
        native("windows-x64", pe, runner([wine], env) if wine else None, pe=True)
    finally:
        if wine and shutil.which(wine):
            server = Path(shutil.which(wine)).with_name("wineserver")
            if server.exists():
                subprocess.run([server, "-w"], check=True, env=env, timeout=60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, default=HERE.parent / "events")
    args = parser.parse_args()
    host = {("Linux", "x86_64"): "linux-x64", ("Linux", "aarch64"): "linux-arm64",
            ("Darwin", "arm64"): "macos-arm64"}[platform.system(), platform.machine()]
    seed = BOOT / "seeds" / ("oil-" + host)
    print(f"{seed} SHA-256 {hashlib.sha256(seed.read_bytes()).hexdigest()} {' '.join(STRICT)}")
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp).resolve(), args.events.resolve(), seed, host)
