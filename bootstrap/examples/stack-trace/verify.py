"""Build both Linux targets, resolve a sample and exercise failure cases."""
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
EMULATORS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}
SOURCES = ("--source", "main.oil", "--source", "gauge.oil")
OUTPUT = b"pier -7 mm\n"


def run(*args, data=b"", status=0, error=b"", **options):
    p = subprocess.run(args, input=data, capture_output=True, timeout=30, **options)
    assert (p.returncode, p.stderr) == (status, error), p
    if error:
        assert not p.stdout, p
    return p.stdout


def check_execution(emulator, app, frames, target):
    # One instruction per translation block. Keep only guest PCs, ignoring
    # QEMU's host addresses. Check both transfers and both continuations.
    log = app.with_suffix(".log")
    step = "-one-insn-per-tb" if b"-one-insn-per-tb" in run(emulator, "-help") else "-singlestep"
    assert run(emulator, step, "-d", "exec,nochain", "-D", log, app) == OUTPUT
    pcs = [int(pc, 16) for pc in re.findall(rb"\[[^/\n]+/([0-9a-f]+)/", log.read_bytes())]
    leaf, inner, outer = frames
    width = 5 if target == "linux-x64" else 4
    pos = 0
    for caller, callee in [(outer, inner), (inner, leaf)]:
        pos = pcs.index(int(caller["address"], 16) - width, pos) + 1
        assert pcs[pos] == int(callee["functionStart"], 16)
    for frame in frames:
        pos = pcs.index(int(frame["address"], 16), pos) + 1
    print(f"{target} confirmed both calls, the subtraction and both resumes in QEMU")


def check_frames(target, stamp, stack, raw, listing):
    report = json.loads(raw)
    assert report["schema"] == "oil.addr.v1" and report["target"] == target
    assert report["imageChecked"] and report["snapshot"] == stamp
    assert [f["path"] for f in report["files"]] == ["main.oil", "gauge.oil"]
    frames = report["frames"]
    expected = [
        ("pc", "height", 1, 4, "    sample.mm - datum"),
        ("return", "report", 0, 5, "    let delta = height(sample, 25);"),
        ("return", "main", 0, 12, "    report();"),
    ]
    rows = stack.splitlines(keepends=True)
    assert len(frames) == len(rows) == len(expected)
    lines = []
    for i, (kind, name, file, line, text) in enumerate(expected):
        f = frames[i]
        assert f["mapped"] and f["statement"] and f["index"] == i
        assert (f["kind"], f["function"]) == (kind, name)
        assert rows[i] == f'{kind} {f["address"]}\n'.encode()
        assert int(f["lookup"], 16) == int(f["address"], 16) - (kind == "return")
        loc = f["location"]
        assert (loc["fileIndex"], loc["line"], loc["column"], loc["text"]) == (file, line, 5, text)
        path = report["files"][file]["path"]
        lines.append(f'{f["address"]}\t{name}+{f["offset"]}\t{path}:{line}:5\n')
    assert listing == "".join(lines).encode()
    return rows, frames


def check_target(tmp, host, target, runners):
    work = tmp / target
    work.mkdir()
    for name in ("main.oil", "gauge.oil"):
        (work / name).write_bytes((HERE / name).read_bytes())

    def build(cpu, name, *flags):
        run(*runners[cpu], tmp / f"oil-{cpu}", "build", "--must-use", "--strict-borrows",
            *flags, "--map", name + ".map", "main.oil", "-o", name, "--target", target, cwd=work)

    def read(*args, **options):
        answers = [run(*runner, tmp / f"oaddr-{cpu}", *args, cwd=work, **options)
                   for cpu, runner in runners.items()]
        assert answers[0] == answers[-1]
        return answers[0]

    build(host, "full")
    build(host, "app", "--reachable")
    stamp = read("--image", "app", "--snapshot", *SOURCES, "app.map").strip().decode()
    assert re.fullmatch("[0-9a-f]{64}", stamp)
    pinned = ("--expect", stamp, *SOURCES)
    app = work / "app"
    for cpu in runners:
        if cpu != host:
            build(cpu, "cross", "--reachable")
            assert (work / "cross").read_bytes() == app.read_bytes()
            assert (work / "cross.map").read_bytes() == (work / "app.map").read_bytes()
    if target in runners:
        assert run(*runners[target], app) == run(*runners[target], work / "full") == OUTPUT
    assert app.stat().st_size < (work / "full").stat().st_size
    assert b"\tabove\t" in read("--image", "full", "--functions", "full.map")
    listing = read("--image", "app", *pinned, "--functions", "app.map")
    assert {row.split(b"\t")[2] for row in listing.splitlines()} == {b"height", b"report", b"main"}
    stack = run(sys.executable, "-IB", HERE / "frames.py", app, data=listing)
    (work / "stack").write_bytes(stack)

    def resolve(data, status=0, error=b"", image="app", side="app.map", pin=pinned):
        return read("--image", image, *pin, "--json", "--stack", "-", side,
                    data=data, status=status, error=error)

    raw = read("--image", "app", *pinned, "--json", "--stack", "stack", "app.map")
    assert raw == resolve(stack)
    locations = read("--image", "app", *pinned, "--stack", "stack", "app.map")
    rows, frames = check_frames(target, stamp, stack, raw, locations)
    if os.getenv(EMULATORS[target]):
        check_execution(os.environ[EMULATORS[target]], app, frames, target)

    # main resumes exactly at the next statement. Mistagging moves the location.
    assert frames[-1]["address"] == frames[-1]["rangeEnd"]
    plain = json.loads(resolve(rows[2].replace(b"return", b"pc")))["frames"][0]
    assert plain["location"]["line"] == 13 and plain["location"]["text"] == '    print(" mm")'

    # oaddr preserves explicit misses and cannot infer an omitted caller.
    missing = json.loads(resolve(rows[0] + b"pc 0\n" + rows[2], status=1))["frames"]
    miss = dict(index=1, kind="pc", address="0x0", lookup="0x0", mapped=False)
    assert missing == [frames[0], miss, frames[2]]
    assert json.loads(resolve(rows[0] + rows[2]))["frames"] == [frames[0], dict(frames[2], index=1)]
    resolve(b"", 2, b"oaddr: empty, oversized or binary stack\n")
    resolve(stack + b"return 0\n", 2, b"oaddr: zero return address\n")
    resolve(stack, 2, b"oaddr: image does not match map\n", image="full")

    # Build a genuine stale map. Move the statement two columns right,
    # keeping the same paths, line lengths, function names and machine code.
    gauge = work / "gauge.oil"
    source = gauge.read_bytes()
    gauge.write_bytes(source.replace(b"    sample.mm - datum", b"      sample.mm-datum"))
    build(host, "old", "--reachable")
    gauge.write_bytes(source)
    assert (work / "old").read_bytes() == app.read_bytes()
    stale = json.loads(resolve(stack, side="old.map", pin=()))
    assert stale["imageChecked"] and stale["frames"][0]["location"]["column"] == 7
    resolve(stack, 2, b"oaddr: snapshot mismatch\n", side="old.map")

    # A source-only edit in a discarded function also breaks the saved pin.
    gauge.write_bytes(source.replace(b"> 0", b"< 0"))
    resolve(stack, 2, b"oaddr: snapshot mismatch\n")
    print(f"{target} verified source locations, return boundary, missing frames and mismatched artifacts")


def verify(tmp):
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not host:
        raise SystemExit("Run on Linux x64 or ARM64")
    runners = {host: []}
    guest = "linux-arm64" if host == "linux-x64" else "linux-x64"
    key = EMULATORS[guest]
    if os.getenv(key):
        runners[guest] = [os.environ[key]]
    else:
        print(f"Set {key} to execute {guest}. Checking its image and map on {host}.")
    seed = BOOT / "seeds" / f"oil-{host}"
    for cpu in runners:
        run(seed, "build", BOOT / "oil.oil", "-o", tmp / f"oil-{cpu}", "--target", cpu)
        run(BOOT / "tools/oaddr/build.sh", tmp / f"oaddr-{cpu}", cpu,
            env=dict(os.environ, OIL_SEED=str(seed)))
    for target in EMULATORS:
        check_target(tmp, host, target, runners)


with tempfile.TemporaryDirectory() as folder:
    verify(Path(folder))
