"""Replay the frozen OTRP v1 file with all six shipping drivers."""

import json
import os
import runpy
import shutil
import struct
import sys
from itertools import zip_longest
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
APP = BOOT / "examples/transit"
HOSTS = BOOT / "agent/capabilities"
sys.path.insert(0, str(APP / "core"))
from oracle import EDIT, HEADER, Shuttle, fnv1a, transcript
sys.path.pop(0)

# Reuse HOST-1's actual compiler selection, PE bootstrap, private Wine
# prefix, process handling and CPU/image checks. The Mac harness imports
# a different module named verify, so keep the two namespaces separate.
host = SimpleNamespace(**runpy.run_path(str(HOSTS / "verify.py")))
sys.path.insert(0, str(BOOT / "targets/macos"))
from verify_shared import execute
sys.path.pop(0)

FIXTURE = "836aa908e87032d5a9645c4b5ed67cad2f978c74b0d4a12818ef6b95ea90c38a"
TICKS = "74c258a618dbafbda442b25612db3e107529a44a20d117eeb7379a89539c0b5b"
TRACE = "941c17b24a1a09e19e5db9ac2bc531f249bcb45d1d48c8ba7083fabd2a1aa827"


def checkpoints(data):
    """Pair independent post-step hashes with pre-step edits in event order."""
    if host.digest(data) != FIXTURE:
        raise ValueError("changed seed-42 v1.bin")
    ticks = transcript(data)
    if host.digest(ticks) != TICKS:
        raise ValueError("changed v1 oracle transcript")
    edits = list(EDIT.iter_unpack(data[HEADER.size:]))
    stops, routes = [bytes(3)] * 16, [None] * 8
    applied = 0
    for tick, line in enumerate(ticks.splitlines(keepends=True)):
        while applied < len(edits) and edits[applied][1] == tick:
            number, _, kind, subject, a, b, _ = edits[applied]
            if kind == 1:
                stops[subject] = bytes((1, a, b))
            elif kind == 2:
                routes[subject] = Shuttle(a, b, tick)
            else:
                routes[subject].dwell = a
            applied = number
            # A new route has elapsed zero. Existing routes retain their
            # position from the last completed tick until this tick steps.
            state = struct.pack("<II", tick, number) + b"".join(stops)
            state += b"".join(r.state_after(tick - 1) if r else bytes(7) for r in routes)
            yield tick, applied, "edit", b"%d\n" % fnv1a(state)
        for route in routes:
            if route:
                route.state_after(tick)
        yield tick, applied, "step", line


def first_difference(data, expected, actual):
    rows = actual.splitlines(keepends=True)
    for index, (point, line) in enumerate(zip_longest(expected, rows)):
        tick, last, phase, want = point or (None, len(data) // EDIT.size - 1, "extra", None)
        if want == line:
            continue
        # A step can occur with no new edit. Preserve the cursor without
        # accusing an unrelated earlier event of causing the mismatch.
        event = None
        if last and tick is not None:
            offset = HEADER.size + (last - 1) * EDIT.size
            record = data[offset:offset + EDIT.size]
            fields = EDIT.unpack(record)
            if fields[1] == tick:
                event = dict(zip(("id", "tick", "kind", "subject", "a", "b", "reserved"), fields))
                event.update(offset=offset, hex=record.hex())
        return dict(checkpoint=index, tick=tick, phase=phase, lastApplied=last, event=event,
                    expected=want.decode() if want else None,
                    observed=line.decode("ascii", "backslashreplace") if line else None)


def run_target(target, matrix, work, data, args):
    command, runner, mode, env = host.compiler(target, work, args)
    driver = matrix["drivers"][matrix["targets"][target]["driver"]]
    wasm = target.startswith("wasm")
    sources = ["events.oil", "sim.oil", "replay.oil", "trace.oil", "wasm.oil" if wasm else "native.oil"]
    image = work / (target + (".exe" if target == "windows-x64" else ".app"))

    def compile_args(key):
        return [a.format(output=image.name, target=target) for token in driver[key]
                for a in (sources if token == "{source}" else [token])]

    check = compile_args("checkArgs") if driver["checkArgs"] else None
    build = compile_args("buildArgs")
    if check:
        checked = host.run([*command, *check], work, env=env, timeout=90)
        if not json.loads(checked.stdout)["ok"]:
            raise ValueError((target, checked.stdout))
    host.run([*command, *build], work, env=env, timeout=90)
    host.verify_image(target, image.read_bytes())
    if target == "macos-arm64":
        if (work / "macos/oil-macos").read_bytes() != (BOOT / "seeds/oil-macos-arm64").read_bytes():
            raise ValueError("Darwin seed did not reproduce")
        mode = "Mach-O entry via Linux ARM64 syscall harness under QEMU"
        result = execute(work, [os.environ["QEMU_AARCH64"]], image.read_bytes(), data=data)
    else:
        if wasm:
            runner = ["node", HERE / "wasm.mjs"]
        if runner is None:
            raise ValueError("missing runner for " + target)
        result = host.run([*runner, image], work, env=env, data=data, timeout=90)
    if result.returncode or result.stderr:
        raise ValueError((target, result.returncode, result.stderr[:500]))
    return dict(mode=mode, compilerSha256=host.digest(Path(command[-1]).read_bytes()),
                check=check, build=build, imageSha256=host.digest(image.read_bytes()),
                traceSha256=host.digest(result.stdout)), result.stdout


def verify(work, out, seed):
    data = (APP / "events/v1.bin").read_bytes()
    expected = list(checkpoints(data))
    trace = b"".join(p[-1] for p in expected)
    if len(expected) != 19977 or host.digest(trace) != TRACE:
        raise ValueError("changed v1 edit or step oracle")
    (out / "expected.txt").write_bytes(trace)
    shared = [APP / "events/events.oil", APP / "core/sim.oil", APP / "core/replay.oil",
              HERE / "trace.oil", HERE / "native.oil", HERE / "wasm.oil"]
    for path in shared:
        shutil.copyfile(path, work / path.name)
    matrix = json.loads((HOSTS / "matrix.json").read_bytes())
    targets = [t for t, spec in matrix["targets"].items() if spec["tier"] == "shipping"]
    if set(targets) != {"linux-x64", "linux-arm64", "macos-arm64", "windows-x64", "wasm", "wasm-runtime"}:
        raise ValueError("review changed shipping targets")
    args = SimpleNamespace(seed=seed, guest_seed=None)
    runs = {}
    first = None
    try:
        for target in targets:
            print("Transit", target, file=sys.stderr, flush=True)
            runs[target], actual = run_target(target, matrix, work, data, args)
            (out / (target + ".txt")).write_bytes(actual)
            diff = first_difference(data, expected, actual)
            if diff:
                runs[target]["firstDivergence"] = diff
                if first is None or diff["checkpoint"] < first["checkpoint"]:
                    first = dict(target=target, fixtureSha256=FIXTURE, **diff)
                    (out / "first-divergence.json").write_text(json.dumps(first, indent=2) + "\n")
    finally:
        if (work / "prefix").exists():
            server = Path(shutil.which(os.environ["WINE"])).with_name("wineserver")
            host.run([server, "-w"], work, env=dict(os.environ, WINEPREFIX=str(work / "prefix")), timeout=90)
    return dict(seed=42, events=10000, ticks=9977, fixtureSha256=FIXTURE, stepsSha256=TICKS,
                traceSha256=TRACE, sources={p.name: host.digest(p.read_bytes()) for p in shared},
                targets=runs, firstDivergence=first)
