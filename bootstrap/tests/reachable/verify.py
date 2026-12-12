"""Verify Linux --reachable builds and optionally time native builds and runs."""
import argparse
import hashlib
import itertools
import json
import os
import platform
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BOOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BOOT / "tests" / "targets"))
from check_elf import MACHINES, check_elf

HOST = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
SEED = [BOOT / "seeds" / f"oil-{HOST}"]
REACH = "--reachable"
STRICT = "--strict-borrows"
MUST = "--must-use"
ENTRY = "tests/reachable/main.oil"
LIVE = set("main show start finish repair dormant relay apply twice label text".split())


def run(command, data=b"", error=None):
    p = subprocess.run(command, input=data, cwd=BOOT, capture_output=True, timeout=60)
    if error:
        assert p.returncode == 2 and not p.stdout and p.stderr.startswith(error.encode() + b" "), p
        return
    assert p.returncode == 0 and not p.stderr, (command, p.returncode, p.stderr, p.stdout[:200])
    return p.stdout


def build(cc, target, path, sources, *flags):
    assert not run([*cc, "build", *flags, *sources, "-o", path, "--target", target])
    return path.read_bytes()


def check_maps(tmp, target, compilers, runner, reader):
    full, side = tmp / "full", tmp / "full.map"
    expected = build(SEED, target, full, [ENTRY], "--map", side)
    check_elf(expected, target, pixels=True)
    assert b"discard this literal" in expected
    cc = compilers[HOST]
    assert build(cc, target, tmp / "default", [ENTRY]) == expected
    assert build(cc, target, tmp / "mapped", [ENTRY], "--map", tmp / "map", STRICT) == expected
    assert side.read_bytes() == (tmp / "map").read_bytes()

    image, mapping = tmp / "live", tmp / "live.map"
    kept = build(cc, target, image, [ENTRY], REACH, "--map", mapping)
    check_elf(kept, target)
    assert len(kept) < len(expected) and b"discard this literal" not in kept
    assert b"retained by export" in kept
    if runner is not None:
        assert run([*runner, image]) == run([*runner, full]) == b"42\n7\n"
    for option in ("--functions", "--lines"):
        rows = run([reader, "--image", image, option, mapping]).decode().splitlines()
        names = set()
        for row in rows:
            begin, end, name, where = row.split("\t")
            names.add(name)
            path, line, column = where.split(":")
            source = (BOOT / path).read_text().splitlines()[int(line) - 1]
            if option == "--functions":
                assert source[int(column) - 1:].startswith(name + "("), row
            assert int(begin, 16) < int(end, 16) <= 0x400000 + len(kept), row
        assert names == LIVE and int(end, 16) == 0x400000 + len(kept), rows
        if option == "--functions":
            assert len(rows) == len(LIVE)
        else:
            assert any(row.endswith("\tmain\t" + ENTRY + ":6:5") for row in rows)

    for cpu, compiler in compilers.items():
        assert build(compiler, target, tmp / f"{cpu}-plain", [ENTRY], REACH) == kept
        # Non-running model declarations still undergo signature checking.
        assert build(compiler, target, tmp / cpu, [ENTRY, "models/fixed.oil", "models/counter.oil"],
                     REACH) == kept
        for i, order in enumerate(itertools.permutations([REACH, STRICT, MUST, "--map"])):
            another = tmp / f"{cpu}-{i}.map"
            flags = list(order)
            flags.insert(flags.index("--map") + 1, another)
            assert build(compiler, target, tmp / f"{cpu}-{i}", [ENTRY], *flags) == kept
            assert another.read_bytes() == mapping.read_bytes()


def wildcards(tmp, target, compilers, runner):
    # The only call to fallback comes from a wildcard. The unused function
    # must still consume its result on every path when --must-use is active.
    live = """enum Input { A(u64), B(bool) }
fn main()->unit needs{stdout}{print(tag(Input.B(true),ok(9)))}
fn tag(v:Input,r:result)->u64{match v{Input.A(n) if n>0{consume(r)} _ {fallback(r)}}}
fn consume(r:result)->u64{match r{ok(n){n}err(e){0}}}
fn fallback(r:result)->u64{consume(r)}
"""
    dead = "fn dead(v:Input,r:result)->u64{match v{Input.A(n) if n>0{consume(r)} _ {0}}}"
    source = tmp / "wild.oil"
    source.write_text(live)
    full = build(SEED, target, tmp / "wild-full", [source], MUST, STRICT)
    source.write_text(live + dead)
    for cpu, compiler in compilers.items():
        path = tmp / f"wild-{cpu}"
        side = tmp / f"wild-{cpu}.map"
        run([*compiler, "build", REACH, "--map", side, STRICT, MUST, source,
             "-o", path, "--target", target],
            error="discarded result (use it on every path or bind with let _discard_REASON)")
        assert not path.exists() and not side.exists()
        assert build(compiler, target, path, [source], REACH, STRICT, "--map", side) == full
        assert struct.unpack_from("<Q", side.read_bytes(), 48)[0] == 4
        if runner is not None:
            assert run([*runner, path]) == b"9\n"


def rejections(tmp, target, compilers):
    bad = tmp / "bad.oil"
    dest, side = tmp / "rejected", tmp / "rejected.map"
    for declaration, message in [
        ("fn bad()->u64{false}", "return type mismatch"),
        ("fn bad()->unit{print(42)}", "missing effect"),
        ("fn bad()->u8{256}", "return outside declared range"),
        ("fn bad()->unit{unknown()}", "unknown function"),
        ("fn bad()->unit{other()} fn other()->unit{bad()}", "recursive call cycle"),
        ("fn bad()->unit{let x=run(defer(action,1),true);}"
         "fn action(n:u64,s:bool)->result needs{stdout}{ok(n)}", "missing effect for run"),
        ("fn bad()->unit{receive(noisy)} fn receive(f:fn()->unit)->unit{f()}"
         "fn noisy()->unit needs{stdout}{}", "callback must be pure"),
        ("fn bad()->unit{let x=wrong(false);} fn wrong(n:u64)->u64{n}", "invalid arguments"),
    ]:
        bad.write_text(declaration + " fn main()->unit{}")
        for compiler in compilers.values():
            run([*compiler, "build", REACH, "--map", side, STRICT, bad, "-o", dest,
                 "--target", target], error=message)
            assert not dest.exists() and not side.exists()
            run([*compiler, "build", REACH, bad, "-o", dest, "--target", target], error=message)
            assert not dest.exists()
    bad.write_text("fn bad(s:slice)->unit needs{native}{borrow v=s;let x=slice_put(s,0,1);}"
                   "fn main()->unit{}")
    for compiler in compilers.values():
        run([*compiler, "build", STRICT, REACH, bad, "-o", dest, "--target", target],
            error="cannot write to slice while borrowed")
        assert not dest.exists()
    bad.write_text("fn main()->unit{} fn update()->u64{0}")
    run([*compilers[HOST], "build", REACH, bad, "models/counter.oil", "-o", dest, "--target", target],
        error="wrong model callback signature")
    assert not dest.exists()
    run([*compilers[HOST], "build", REACH, REACH, ENTRY, "-o", dest], error="duplicate --reachable")
    assert not dest.exists()


def boundaries(tmp, target, compiler, runner):
    # Fill the function table, including colliding names. The only surviving
    # functions have backward edges. Compare to deleting the others by hand.
    count = 16384 - (BOOT / "oil.oil").read_bytes().count(b'builtin("') - 1
    funcs = [f"fn widget{i:04d}()->u64{{{i}}}\n" for i in range(count)]
    main = ("fn main()->unit needs{stdout}{print(widget0018());print(widget0102());"
            f"print(widget{count-1}())}}")
    large, small = tmp / "large.oil", tmp / "small.oil"
    large.write_text("".join(funcs) + main)
    small.write_text(funcs[18] + funcs[102] + funcs[-1] + main)
    dest = tmp / "many"
    assert build(compiler, target, dest, [large], REACH) == build(SEED, target, tmp / "few", [small])
    if runner is not None:
        assert run([*runner, dest]) == f"18\n102\n{count-1}\n".encode()
    # In an all-live ordered program ARM64 must still materialize the
    # callback address across the entire literal. Check live pixels too.
    large.write_text('fn id(x:u64)->u64{x} fn pad()->bytes{"' + 'x' * 1_100_000 +
                     '"} fn apply(f:fn(u64)->u64)->u64{f(42)}'
                     'fn main()->unit needs{native,stdout}{let v=pixel_store(0,apply(id));'
                     'print(pixel_load(0));print(len(pad()))}')
    exe = tmp / "far"
    data = build(compiler, target, exe, [large], REACH)
    check_elf(data, target, pixels=True)
    assert data == build(SEED, target, tmp / "original", [large])
    if runner is not None:
        assert run([*runner, exe]) == b"42\n1100000\n"

    # Each unused body fits in the image tail, but together the expanded
    # chains exceed 16 MiB. Only the empty main should consume image space.
    chain = "and_then(" * 31 + "defer(act,1)" + ",act)" * 31
    body = "let plan=" + chain + ";" + "if true{let x=run(plan,true);};" * 9000
    small.write_text("fn main()->unit{}")
    large.write_text("fn act(n:u64,b:bool)->result{ok(n)}" +
                     "".join(f"fn dead{i}()->unit{{{body}}}" for i in range(4)) + small.read_text())
    output = tmp / "overflow"
    run([*compiler, "build", large, "-o", output, "--target", target], error="output too large")
    assert not output.exists()
    assert build(compiler, target, output, [large], REACH, "--map", tmp / "overflow.map") == \
        build(SEED, target, tmp / "empty", [small])


def files(directory, names):
    return [f"{directory}/{name}.oil" for name in names.split()]


def programs():
    index = files("tools/oindex", "scan declarations links query")
    fields = index + files("lib", "ascii parse_u64") + ["targets/macos/sha256.oil"]
    query = index + files("tools/oindex", "buffer json")
    utf8 = files("lib/utf8", "codec packed")
    yield "ofield", fields + files("tools/ofield", "snapshot select main"), ["snapshot", "oil.oil"], b""
    doc = utf8 + query + files("tools/odoc", "search options comments render markdown versions diff main")
    yield "odoc", doc, ["--json", "--all", "--name", "main", "oil.oil"], b""
    session = (query + utf8 + files("lib/json", "strings parse navigation") +
               ["targets/macos/sha256.oil"] + files("tools/osession", "snapshot request context main"))
    yield "osession", session, ["oil.oil"], b'{"mode":"impact","name":"read_input"}\n'
    tail = ["lib/streams/bulk.oil"] + files("tools/otail", "options stream headers main")
    yield "otail", tail, ["-n", "5", "oil.oil"], b""
    yield "oil", ["oil.oil"], ["check", "--json", "oil.oil"], b""


def medians(commands, data, outputs, dest=None):
    samples = [[], []]
    for i in range(33):
        for j in (range(2) if i % 2 == 0 else (1, 0)):
            start = time.perf_counter_ns()
            p = subprocess.run(commands[j], cwd=BOOT, input=data, capture_output=True, check=True)
            elapsed = time.perf_counter_ns() - start
            assert not p.stderr
            if dest:
                assert not p.stdout and dest.read_bytes() == outputs[j]
                dest.unlink()
            else:
                assert p.stdout == outputs[j]
            if i >= 2:
                samples[j].append(elapsed)
    return " / ".join(f"{statistics.median(group)/1e6:.3f}" for group in samples)


def tools(tmp, target, compilers, runner, bench):
    cc = compilers[HOST]
    for name, sources, args, data in programs():
        base = build(SEED, target, tmp / (name + "-base"), sources)
        paths, images, counts = [], [], []
        for suffix, flags in [("plain", []), ("kept", [REACH])]:
            exe = tmp / f"{name}-{suffix}"
            side = tmp / f"{name}-{suffix}.map"
            images.append(build(cc, target, exe, sources, *flags, "--map", side))
            counts.append(struct.unpack_from("<Q", side.read_bytes(), 48)[0])
            paths.append(exe)
        assert images[0] == base
        check_elf(images[1], target)
        if name in ("ofield", "odoc", "osession"):
            assert counts[1] < counts[0] and len(images[1]) < len(base)
        for cpu, compiler in compilers.items():
            assert build(compiler, target, tmp / f"{name}-{cpu}", sources, REACH) == images[1]
        print(f"{target} {name}: {counts[0]} / {counts[1]} functions, "
              f"{len(base)} / {len(images[1])} bytes")
        if runner is None:
            continue
        commands = [[*runner, path, *args] for path in paths]
        outputs = [run(command, data) for command in commands]
        assert outputs[0] == outputs[1] and outputs[0]
        if name == "ofield":
            digest = hashlib.sha256(b"oil.oil\0" + (BOOT / "oil.oil").read_bytes() + b"\0")
            assert outputs[0].strip() == digest.hexdigest().encode()
        elif name == "otail":
            assert outputs[0] == b"".join((BOOT / "oil.oil").read_bytes().splitlines(True)[-5:])
            assert images[1] == base
        else:
            assert json.loads(outputs[0])["ok"]
        if name == "oil":
            assert build([*runner, paths[1]], target, tmp / "self", sources, REACH) == images[1]
        if bench and target == HOST:
            dest = tmp / "timed"
            builds = [[*cc, "build", *flags, *sources, "-o", dest, "--target", target]
                      for flags in ([], [REACH])]
            print("  median ms, build", medians(builds, b"", images, dest),
                  "run", medians(commands, data, outputs))


def verify(tmp, bench):
    runners = {HOST: []}
    for cpu, key in [("linux-x64", "QEMU_X86_64"), ("linux-arm64", "QEMU_AARCH64")]:
        if cpu != HOST and os.environ.get(key):
            runners[cpu] = [os.environ[key]]
    compilers = {}
    for target, runner in runners.items():
        stage = tmp / f"oil-{target}"
        build(SEED, target, stage, ["oil.oil"])
        compilers[target] = [*runner, stage]
        handlers = (BOOT / "tests/reachable/handlers.oil").read_bytes()
        source = (BOOT / ENTRY).read_bytes().replace(b"use handlers;", handlers)
        assert run(compilers[target], source) == run([*runner, BOOT / "seeds" / f"oil-{target}"], source)
    reader = tmp / "oaddr"
    build(SEED, HOST, reader, files("targets/macos", "sha256 image") + files("tools/oaddr", "map image main"))
    for target in MACHINES:
        directory = tmp / target
        directory.mkdir()
        runner = runners.get(target)
        check_maps(directory, target, compilers, runner, reader)
        wildcards(directory, target, compilers, runner)
        rejections(directory, target, compilers)
        boundaries(directory, target, compilers[HOST], runner)
        tools(directory, target, compilers, runner, bench)
    print("Verified both Linux targets. Executed", ", ".join(runners))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bench", action="store_true", help="measure native medians (default / --reachable)")
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder), parser.parse_args().bench)
