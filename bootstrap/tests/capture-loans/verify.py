"""Require exact capture_end diagnostics and check the committed bytes on Linux."""
import argparse
import json
from pathlib import Path
import runpy
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "loan-intervals"))
from verify import build, check, hosts, run

OWNERSHIP = runpy.run_path(str(HERE.parent / "ownership-probes/programs.py"))
OVERLAP = "write overlaps borrowed slice"
STRICT = "--strict-borrows"
HEADER = OWNERSHIP["PRELUDE"] + """
fn expect(r:result, want:u64)->unit needs{native}{
    if value(r) != want { let bad=fault("unexpected length",want); }
}
fn failed(r:result, want:u64)->unit needs{native}{
    match r {
        ok(n) { let bad=fault("unexpected success",n); }
        err(e) { if e != want { let bad=fault("unexpected error",e); } }
    }
}
"""
BEGIN = "expect(capture_begin(8,1),0);"
END = "expect(capture_end(),1);"
LOAN = "borrow v=packed_slice(64,1);"


def outputs():
    yield "text", 'write("x");', b"x"
    yield "utf8", r'let s:bytes=(("λ\n")); let copy=s; let other=""; print(((copy)),);', "λ\n\n".encode()
    yield "newline", 'print("");', b"\n"
    yield "aliases", 'write3("Z"); print3("!"); write1(0); print1(42);', b"Z!\n042\n"
    yield "unsigned", "write(18446744073709551615);", b"18446744073709551615"
    yield "signed", "let signed:i64=-9223372036854775808; print(signed);", b"-9223372036854775808\n"
    yield "byte", "let z=emit_byte(256);", b"\0"
    yield "cells", "let z=write_cells(0,2);", b"\x01\x03"
    yield "packed", "expect(packed_write(0,2),2);", b"\x01\x02"
    yield "nested", "let both=emit_byte(emit_byte(65));", b"A\0"
    yield "invalid-read", 'failed(packed_write(33554432,1),22); write("!");', b"!"
    yield "busy", 'failed(capture_begin(0,1),16); write("!");', b"!"


def ranges():
    # Fill the whole destination. Read a loan before and after the commit,
    # then inspect all eight bytes of every cell, including the spare cell.
    for name, operations, payload in outputs():
        n = len(payload)
        width = 8 * (n + 1)
        for mode, capacity, index in (("last", n, 8 * n - 1), ("adjacent", n + 1, 8 * n), ("overflow", n - 1, 0)):
            commit = n <= capacity
            marker = "@" if commit and index < 8 * n else ""
            finish = f"expect({marker}capture_end(),{n});" if commit else "failed(capture_end(),27);"
            code = f"""
    let a=put_cell(0,513); let b=put_cell(1,3);
    for i in range({width}) {{ let z=packed_set(wrap_add(64,i),255); }};
    let dest=8; let cap={capacity};
    expect(capture_begin(dest,cap),0);
    {operations}
    borrow v=packed_slice({64+index},1);
    let before=value(slice_get(v,0));
    {finish}
    let after=value(slice_get(v,0));
    let x=emit_byte(before); let y=emit_byte(after);
    expect(packed_write(64,{width}),{width});
"""
            memory = bytearray([255]) * width
            if commit:
                memory[:8 * n] = b"".join(c.to_bytes(8, "little") for c in payload)
            yield f"{name}-{mode}", code, bytes([255, memory[index]]) + memory


def controls():
    read = "print(value(slice_get(v,0)));"
    empty = "expect(capture_end(),0);"
    inactive = "failed(capture_end(),9);"
    write = 'write("!");'
    yield "empty", LOAN + BEGIN + 'write("");' + empty + read, b"0\n"
    yield "empty-loan", "borrow v=packed_slice(64,0);" + BEGIN + write + END + "print(cell(8))", b"33\n"
    yield "left", "borrow v=packed_slice(63,1);" + BEGIN + write + END + read, b"0\n"
    yield "expired", BEGIN + write + "if true {" + LOAN + "};" + END + "print(cell(8))", b"33\n"
    yield "ended", BEGIN + write + END + LOAN + inactive + read, b"33\n"
    yield "busy-inner", ("expect(capture_begin(9,1),0);" + LOAN +
                         "failed(capture_begin(8,1),16);" + write + END + read), b"0\n"
    yield "invalid", (LOAN + "failed(capture_begin(8,4194304),22);"
                      "failed(capture_begin(18446744073709551615,1),22);" + write + inactive + read), b"!0\n"
    yield "overflow-latched", (LOAN + BEGIN + 'write("ab"); failed(capture_begin(8,2),16);' +
                               write + "failed(capture_end(),27);" + inactive + read), b"0\n"
    yield "conditional-end", LOAN + BEGIN + "if true {" + empty + "};" + write + inactive + read, b"!0\n"
    yield "skipped", LOAN + "if false {" + BEGIN + "};" + write + inactive + read, b"!0\n"
    yield "skipped-output", LOAN + BEGIN + "if false {" + write + "};" + empty + read, b"0\n"
    yield "stopped", LOAN + "let i=put_cell(0,9);" + BEGIN + write + "process_exit(0);" + END, b""
    yield "grouped", (LOAN + "expect(((capture_begin(8,1))),0);" + write +
                      "let size=match (@capture_end()){ok(n){n} err(e){e}};print(size);" + read), b"1\n33\n"
    yield "unknown-size", LOAN + BEGIN + 'write(text("not empty",""));' + empty + read, b"0\n"
    yield "unknown-start", (LOAN + "let p=put_cell(0,9);expect(capture_begin(cell(0),1),0);" +
                            write + END + read), b"0\n"
    yield "unknown-cap", LOAN + "expect(capture_begin(8,cell(0)),0);" + write + "failed(capture_end(),27);" + read, b"0\n"
    yield "loop", LOAN + BEGIN + 'for i in range(2){write("x");};failed(capture_end(),27);' + read, b"0\n"
    yield "helper-output", LOAN + BEGIN + write + 'extra();failed(capture_end(),27);' + read, b"0\n"
    yield "helper-end", LOAN + BEGIN + "close_empty();" + write + inactive + read, b"!0\n"
    yield "helper-begin", ("relay();" + LOAN + "failed(capture_begin(8,1),16);" +
                           write + END + read + "print(cell(9))"), b"0\n33\n"
    yield "deferred-begin", ("deferred_open();" + LOAN + "failed(capture_begin(8,1),16);" +
                             write + END + read + "print(cell(9))"), b"0\n33\n"
    yield "deferred", (LOAN + BEGIN + write + "let p=defer(append,1);expect(run(p,2),0);"
                       "failed(capture_end(),27);" + read), b"0\n"
    yield "full-loans", ("".join(f"borrow b{i}=packed_slice({i},1);" for i in range(64)) +
                         BEGIN + write + END + "print(cell(8))"), b"33\n"
    yield "recovered", (LOAN + BEGIN + 'write("ab");failed(capture_end(),27);' +
                        BEGIN + write + "expect(@capture_end(),1);" + read), b"33\n"
    yield "last-cell", ("let z=packed_set(33554431,255);borrow v=packed_slice(33554431,1);"
                        "expect(capture_begin(4194303,1),0);" + write + "expect(@capture_end(),1);" +
                        read + "print(cell(4194303))"), b"0\n33\n"


HELPERS = """
fn text(a:bytes,b:bytes)->bytes{b}
fn extra()->unit needs{stdout}{write("x")}
fn close_empty()->unit needs{native,stdout}{expect(capture_end(),0)}
fn relay()->unit needs{native,stdout}{open_at(ok(9))}
fn open_at(r:result)->unit needs{native,stdout}{expect(capture_begin(value(r),1),0)}
fn append(i:u64,n:u64)->result needs{stdout}{write("x");ok(0)}
fn deferred_open()->unit needs{native,stdout}{expect(run(defer(capture_begin,9),1),0)}
"""


def programs():
    seen = set()
    for case in OWNERSHIP["cases"]():
        if case.name.startswith("transfer.capture-"):
            seen.add(case.name)
            marked = case.program().replace("@capture_begin", "capture_begin")
            if case.name.endswith("-3"):
                marked = marked.replace("@", "")
            yield case.name, marked, case.trace()
    assert seen == {f"transfer.capture-{i}" for i in (1, 2, 3)}
    for name, body, trace in (*ranges(), *controls()):
        # The helpers follow main so a forward call can restart an open capture.
        yield name, HEADER + "fn main()->unit needs{native,stdout}{" + body + "}\n" + HELPERS, trace
    # Recovery counts the extra word of a two-field error separately
    # from the may-begin flag carried by the recovery handler.
    yield "recovery-words", "record Issue(start:u64,cap:u64);\n" + HEADER + """
fn fail(n:u64,s:u64)->result<u64,Issue>{err(Issue(n,s))}
fn open(e:Issue,s:u64)->result<u64,Issue> needs{native,stdout}{
    expect(capture_begin(e.start,e.cap),0);ok(s)
}
fn main()->unit needs{native,stdout}{
    let plan=recover(defer(fail,9),open);
    match run(plan,1){ok(n){write(n)} err(e){let bad=fault("failed",e.start);}};
    expect(capture_end(),1);print(cell(9))
}
""", b"49\n"


def exercise(compiler, host, path, marked, trace):
    data = marked.encode()
    path.write_bytes(data.replace(b"@", b""))
    expected = []
    if b"@" in data:
        before, after = data.split(b"@")
        assert after.startswith(b"capture_end()")
        expected = [(OVERLAP, len(before))]
    for mode, flags in (("ordinary", ()), ("strict", (STRICT,))):
        errors = expected if flags else []
        for extra in ((), ("--must-use",)):
            rows = check(compiler, path, flags=flags + extra)
            assert all(r["file"] == str(path) and r["byte"] == r["combinedByte"]
                       and r["code"] == "check" for r in rows), rows
            assert [(r["message"], r["byte"]) for r in rows] == errors, (path, rows, errors)
        image = path.with_suffix("." + mode)
        side = path.with_suffix("." + mode + ".map")
        proc = run(*compiler, "build", "--must-use", *flags, "--map", side, path, "-o", image, "--target", host)
        if errors:
            assert proc.returncode == 2 and not proc.stdout, proc
            assert proc.stderr == f"{OVERLAP} {errors[0][1]}\n".encode(), proc
            assert not image.exists() and not side.exists()
            continue
        assert proc.returncode == 0 and not proc.stderr and not proc.stdout, proc
        output = run(*compiler[:-1], image)
        assert output.returncode == 0 and not output.stderr and output.stdout == trace, (path, trace, output)
        artifacts = image.read_bytes(), side.read_bytes()
        if flags:
            assert artifacts == ordinary, path
        else:
            ordinary = artifacts
    return len(expected)


def recovery(compiler, path):
    # A rejected binding leaves a capture active. Neither the next body nor a
    # later rejected end may inherit it. Test the last of 64 local loan slots.
    full = "".join(f"borrow b{i}=packed_slice({i+1},1);" for i in range(64))
    source = HEADER + "fn main()->unit{}\n"
    errors = []
    for i, (body, message) in enumerate([
        (BEGIN + 'write("!");let x:bool=1@;', "binding type mismatch"),
        (LOAN + "failed(capture_end(),9);", None),
        (full + BEGIN + 'write("!");expect(@capture_end(),1);', OVERLAP),
        (LOAN + BEGIN + 'write("");expect(capture_end(),0);', None),
        (LOAN + BEGIN + 'write("!");expect(@capture_end(),1);', OVERLAP),
    ]):
        source += f"fn probe{i}()->unit needs{{native,stdout}}{{"
        if message:
            errors.append((message, len((source + body.split("@")[0]).encode())))
        source += body.replace("@", "") + "}\n"
    path.write_text(source)
    for flags in ((STRICT,), (STRICT, "--must-use")):
        rows = check(compiler, path, flags=flags)
        assert [(r["message"], r["byte"]) for r in rows] == errors, (rows, errors)


def descriptor_limit(compiler, host, tmp):
    # Fill every descriptor. The last callee carries the may-begin flag
    # alongside 16 extra result tags. It must return to the correct stack
    # depth, and its caller's failed nested begin must stay harmless.
    path = tmp / "limit.oil"
    path.write_text("fn main()->unit{}")
    report = json.loads(run(*compiler, "check", "--json", path).stdout)
    builtins = report["tokenSlots"] - report["tokens"] - 1
    params = ",".join(f"p{i}:result" for i in range(16))
    body = "".join(f"print(number(p{i}));" for i in range(16))
    args = ",".join(f"ok({i})" for i in range(16))
    tail = f"""
fn number(r:result)->u64{{match r{{ok(n){{n}} err(e){{e}}}}}}
fn wide({params})->unit needs{{native,stdout}}{{{body}expect(capture_begin(9,1),0)}}
fn main()->unit needs{{native,stdout}}{{
    wide({args}); {LOAN} failed(capture_begin(8,1),16);write("!");{END}
    print(value(slice_get(v,0)));print(cell(9))
}}
"""
    count = 16384 - builtins - HEADER.count("fn ") - tail.count("fn ")
    source = HEADER + "".join(f"fn f{i}()->unit{{}}\n" for i in range(count)) + tail
    numbers = b"".join(f"{i}\n".encode() for i in range(16))
    exercise(compiler, host, path, source, numbers + b"0\n33\n")
    path.write_text(source + "fn overflow()->unit{}")
    for flags in ((), (STRICT, "--must-use")):
        issue, = check(compiler, path, flags=flags)
        assert issue["message"] == "too many functions", issue


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path)
    parser.add_argument("--both", action="store_true")
    args = parser.parse_args()
    if not __debug__ or not sys.platform.startswith("linux"):
        parser.error("requires Linux with Python assertions enabled")
    runners, _ = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    for host, runner in runners.items():
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            tests = list(programs())
            assert len({name for name, _, _ in tests}) == len(tests)
            rejected = sum(exercise(compiler, host, tmp / (name + ".oil"), marked, trace)
                           for name, marked, trace in tests)
            recovery(compiler, tmp / "recovery.oil")
            descriptor_limit(compiler, host, tmp)
            print(f"{host} verified {len(tests)+1} ordinary executions, {len(tests)+1-rejected} strict executions, "
                  f"{rejected} exact capture_end rejections, 64 loans, 16384 descriptors and recovery", flush=True)


if __name__ == "__main__":
    main()
