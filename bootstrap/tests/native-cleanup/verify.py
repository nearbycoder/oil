"""Compile on_exit directly and exercise Linux and adapted Apple silicon binaries."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(BOOT / "tools")]
from const.verify import run
from generics.verify import hosts
from oscope.verify import traces
from targets.check_elf import check_elf

CHECK = ["check", "--json", "--all", "--checked"]
MODES = {"ordinary": [], "checked": ["--checked"], "reachable": ["--checked", "--reachable"]}
REGIONS = BOOT / "lib/regions/regions.oil"
OVERLAP = "write overlaps borrowed slice"
UNKNOWN = "cannot prove helper write disjoint from borrowed slice"
DROP = "discarded result (use it on every path or bind with let _discard_REASON)"
TERMINATES = "on_exit cannot unwind process termination"
WRITER = "fn poke(p:u64)->unit needs{native}{let changed=packed_set(p,42);}"
REGION_CASE = """
fn nop()->unit{}
fn acquire()->result needs{native}{on_exit nop();region_open(12,8)}
fn release(key:u64)->unit needs{native}{let _discard_released=region_reset(key);}
fn main()->unit needs{native,stdout}{
    match acquire(){
        ok(key){
            on_exit @release(key);
            let written=region_put(key,2,65);
            borrow held=packed_slice(20,1);
            match written { ok(n){print(packed_get(14))} err(e){print("bad write")} }
        }
        err(e){print("bad key")}
    };
    print(packed_get(14))
}
"""


def examples(tmp):
    # Use the existing acquisition oracle and descriptor fixture. No
    # lowerer runs here, and the compiler sees the original source files.
    for name, lines, args in traces(tmp):
        yield [BOOT / "tools/oscope" / (name + ".oil")], ("\n".join(lines) + "\n").encode(), args
    for path in sorted(HERE.glob("*.oil")):
        yield [path], path.with_suffix(".out").read_bytes(), []

    def source(name, code):
        path = tmp / (name + ".oil")
        path.write_text(code)
        return path

    yield [REGIONS, source("regions", REGION_CASE.replace("@", ""))], b"65\n0\n", []
    # Fill the last local and the last registration. Reuse both after
    # leaving the first arm, then exercise repeated transfers in a loop.
    registrations = "".join(f"on_exit print({i});" for i in range(64))
    full = ("fn nop()->unit{}fn main()->unit needs{stdout}{if true{" + registrations
            + "};if true{" + "on_exit nop();" * 64 + "};"
            + "for i in range(100000){on_exit nop();if i<99999{continue};break};print(64)}")
    yield [source("capacity", full)], "".join(f"{i}\n" for i in [*reversed(range(64)), 64]).encode(), []

    # All sixteen parameter positions carry both a tag and a payload.
    params = ",".join(f"r{i}:result" for i in range(16))
    body = "".join(f"match r{i}{{ok(x){{print(x)}}err(e){{write(\"E\");print(e)}}}};" for i in range(16))
    values = ",".join(f"{'err' if i % 2 else 'ok'}({i})" for i in range(16))
    expected = "".join(f"{'E' if i % 2 else ''}{i}\n" for i in range(16))
    code = (f"fn main()->unit needs{{stdout}}{{on_exit emit({values});}}"
            f"fn emit({params})->unit needs{{stdout}}{{{body}}}")
    yield [source("tags", code)], expected.encode(), []


def refusals():
    for body, message in [
        ("on_exit nop()@", "expected ';' after on_exit"),
        ("on_exit @nop;", "expected on_exit name(arguments);"),
        ("on_exit @nop(1);", "invalid arguments"),
        ("on_exit @missing();", "unknown function"),
        ("on_exit @cell(0);", "on_exit requires a function returning unit"),
        ("on_exit @fail();", "on_exit requires a function returning unit"),
        ("on_exit @process_exit(1);", TERMINATES),
        ("on_exit nop(); @process_exit(1)", TERMINATES),
        ("on_exit nop(); if true{let n=@fault(\"x\",1);}", TERMINATES),
        ("let n=fault_status(\"x\",1,2);on_exit @nop();", TERMINATES),
        ("on_exit @stop();", TERMINATES),
        ("on_exit nop(); @break", "loop control outside loop"),
        ("on_exit nop(); let @r=ok(1);", DROP),
        ("on_exit poke(@256);", "argument outside declared range"),
        ("on_exit nop();" * 64 + "on_exit @nop();", "too many active cleanups (limit 64)"),
        ("let x=0;" + "on_exit print(1);" * 63 + "on_exit @print(2);", "too many local slots (limit 64)"),
    ]:
        code = ("fn nop()->unit{}fn stop()->unit needs{native}{process_exit(0)}"
                "fn poke(x:u8)->unit{}fn fail()->result{ok(0)}"
                "fn main()->unit needs{native,stdout}{" + body + "}")
        yield code, message
    yield "fn main()->unit{on_exit @print(1);}", "missing effect"
    yield 'fn main()->unit needs{stdout}{on_exit print(@f"later {42}");}', (
        "interpolated string requires print, write or format")
    yield ("fn noisy()->unit needs{stdout}{print(1)}fn main()->unit{on_exit @noisy();}"), "missing effect"
    yield "fn f(k:fn()->unit)->unit{on_exit @k();}fn main()->unit{}", "on_exit requires a named function"
    yield ('fn other()->result<u64,bytes>{err("x")}'
           'fn f()->result needs{stdout}{on_exit print(1);let n=@try other();ok(n)}'
           'fn main()->unit{}'), "try error type mismatch"
    for body, message in [
        ("borrow v=packed_slice(2,1);on_exit @poke(2);", OVERLAP),
        ("on_exit @poke(2);borrow v=packed_slice(2,1);", OVERLAP),
        ("on_exit @poke(cell(0));borrow v=packed_slice(1,1);", UNKNOWN),
        ("for i in range(2){on_exit @poke(2);borrow v=packed_slice(2,1);continue}", OVERLAP),
        ("for c in slice(packed_slice(2,1)){on_exit @poke(2);break}", OVERLAP),
    ]:
        yield WRITER + "fn main()->unit needs{native}{" + body + "}", message
    yield (WRITER + "fn relay(p:u64)->unit needs{native}{on_exit poke(p);}"
           "fn main()->unit needs{native}{borrow v=packed_slice(2,1);@relay(2)}"), OVERLAP
    yield (WRITER + "fn f(input:result)->result needs{native}{on_exit @poke(2);"
           "borrow v=packed_slice(2,1);let n=try input;ok(n)}fn main()->unit{}"), OVERLAP
    yield ("fn fill(s:slice)->unit needs{native}{let _discard_r=slice_put(s,0,42);}"
           "fn main()->unit needs{native}{let s=packed_slice(2,1);on_exit @fill(s);borrow v=s;}"), (
               "cannot pass borrowed source to mutable parameter")
    yield ("fn pair(a:slice,b:slice)->unit needs{native}{borrow v=a;let _discard_r=slice_put(b,0,42);}"
           "fn main()->unit needs{native}{let s=packed_slice(2,1);on_exit @pair(s,s);}"), (
               "arguments alias during a borrow")
    # A conditional commit on try failure cannot discharge a later
    # successful path's pending capture or hide its overlapping write.
    yield ('fn close()->unit needs{native,stdout}{let _discard_end=capture_end();}'
           'fn f(input:result)->result needs{native,stdout}{let _discard_open=capture_begin(0,1);'
           'on_exit @close();borrow v=packed_slice(0,1);let n=try input;write("a");ok(n)}'
           'fn main()->unit{}'), UNKNOWN
    yield REGION_CASE.replace("packed_slice(20", "packed_slice(14"), OVERLAP


def rejection(folder, i, marked, message, check_source):
    before, after = ("// π\r\n" + marked).encode().split(b"@")
    path = folder / f"reject-{i}.oil"
    path.write_bytes(before + after)
    sources = [REGIONS, path] if "region_open" in marked else [path]
    check = check_source(sources)
    assert check.returncode == 2, (marked, check)
    issue, = json.loads(check.stdout)["diagnostics"]
    offset = len(before) + sum(p.stat().st_size + 1 for p in sources[:-1])
    assert not check.stderr and issue["file"] == str(path), check
    assert (issue["message"], issue["byte"], issue["combinedByte"]) == (message, len(before), offset), (marked, issue)
    assert (issue["line"], issue["column"]) == (before.count(b"\n") + 1, len(before) - before.rfind(b"\n"))
    return sources, offset


def reject(compiler, targets, folder, i, marked, message):
    sources, offset = rejection(folder, i, marked, message, lambda paths: run([*compiler, *CHECK, *paths], 2))
    for target in targets:
        exe = folder / f"reject-{i}-{target}"
        side = exe.with_suffix(".map")
        build = run([*compiler, "build", "--checked", "--map", side, *sources, "-o", exe, "--target", target], 2)
        assert not build.stdout and build.stderr == f"{message} {offset}\n".encode(), (marked, build)
        assert not exe.exists() and not side.exists()


def recovery(compiler, folder):
    # A rejected replay abandons the complete frame chain. Restart the
    # next function with no leftover registrations, even on forward calls.
    path = folder / "recovery.oil"
    code = "".join(f"fn f{i}()->unit needs{{native}}{{on_exit poke({p});"
                   "borrow v=packed_slice(2,1);}\n" for i, p in enumerate([2, 1, 2, 3]))
    path.write_text(code + WRITER + "fn main()->unit{}")
    issues = json.loads(run([*compiler, *CHECK, path], 2).stdout)["diagnostics"]
    assert [(row["line"], row["message"]) for row in issues] == [(1, OVERLAP), (3, OVERLAP)], issues


def verify(tmp, seeds, both):
    runners, targets = hosts()
    if "linux-x64" not in targets or (both and len(runners) != 2):
        sys.exit("Requires Linux. Set QEMU_AARCH64 or QEMU_X86_64 for --both.")
    programs, bad, seen = list(examples(tmp)), list(refusals()), {}
    for host, runner in runners.items():
        folder = tmp / host
        folder.mkdir()
        oil = seeds / ("oil-" + host)
        digest = hashlib.sha256(oil.read_bytes()).hexdigest()
        if seeds.resolve() == (BOOT / "seeds").resolve():
            assert f"{digest}  seeds/{oil.name}" in (BOOT / "SHA256SUMS").read_text().splitlines()
        compiler = [*runner, oil]
        print(host, digest, *CHECK, "build", MODES, flush=True)
        for sources, expected, args in programs:
            path = sources[-1]
            checked = run([*compiler, *CHECK, *sources])
            assert json.loads(checked.stdout)["ok"] and not checked.stderr, checked
            for target in targets:
                for mode, flags in MODES.items():
                    exe = folder / f"{path.stem}-{target}-{mode}"
                    side = exe.with_suffix(".map")
                    result = run([*compiler, "build", *flags, "--map", side, *sources, "-o", exe, "--target", target])
                    assert not result.stdout and not result.stderr, result
                    pair = exe.read_bytes(), side.read_bytes()
                    check_elf(pair[0], target)
                    key = path, target, mode == "reachable"
                    assert seen.setdefault(key, pair) == pair, (host, key, mode)
                    if target == host:
                        result = run([*runner, exe, *args], input=b"B")
                        assert result.stdout == expected and not result.stderr, (path, result, expected)
        for i, case in enumerate(bad):
            reject(compiler, targets, folder, i, *case)
        recovery(compiler, folder)
        print(f"{host} ran {len(programs)} native cleanup programs in three modes, "
              f"checked {len(bad)} refusals and diagnostic recovery")

    mac = seeds / "oil-macos-arm64"
    if "linux-arm64" in runners and mac.is_file():
        sys.path.insert(0, str(BOOT / "targets/macos"))
        from verify_shared import execute
        folder = tmp / "macos-arm64"
        folder.mkdir()
        compiler = mac.read_bytes()
        runner = runners["linux-arm64"]

        def check_source(paths):
            return execute(folder, runner, compiler, [*CHECK, *paths])

        for paths, expected, args in programs:
            checked = check_source(paths)
            assert checked.returncode == 0 and json.loads(checked.stdout)["ok"], (paths, checked)
            image = folder / paths[-1].stem
            built = execute(folder, runner, compiler, ["build", "--checked", *paths, "-o", image])
            assert built.returncode == 0 and not built.stderr, built
            result = execute(folder, runner, image.read_bytes(), args, data=b"B")
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), (paths, result)
        for i, (marked, message) in enumerate(bad):
            sources, offset = rejection(folder, i, marked, message, check_source)
            image = folder / f"reject-{i}"
            built = execute(folder, runner, compiler, ["build", "--checked", *sources, "-o", image])
            assert (built.returncode, built.stdout, built.stderr) == (2, b"", f"{message} {offset}\n".encode()), built
            assert not image.exists()
        print(f"macos-arm64 {hashlib.sha256(compiler).hexdigest()} --checked ran {len(programs)} "
              f"programs and checked {len(bad)} refusals through the Linux ARM64 adapter")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seeds", nargs="?", type=Path, default=BOOT / "seeds")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp), args.seeds, args.both)
