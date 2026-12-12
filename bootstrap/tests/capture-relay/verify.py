"""Check when an Oil helper commits a known capture opened by its caller."""
import argparse
from importlib import import_module
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
checks = import_module("helper-loans.verify")
local = import_module("capture-loans.verify")


def witnesses():
    # The loan starts on invocation and both reads happen inside finish.
    source = (HERE / "finish.oil").read_text()
    site = "finish(packed_slice"
    assert source.count(site) == 1
    for cell, after in [(2, 33), (3, 65)]:
        program = source.replace("begin(2,", f"begin({cell},")
        if cell == 2:
            program = program.replace(site, "@" + site)
        trace = f"65\n{after}\n1\n".encode()
        yield f"borrow-{cell}", program, trace
        # The inner destination would reverse each decision if the busy
        # begin replaced the outer capture.
        nested = f"let busy = match capture_begin({5-cell}, 1) {{ ok(n) {{ n }} err(e) {{ e }} }};"
        yield f"nested-{cell}", program.replace('write("!")', nested + ' write("!")'), trace

    # Keep the last borrowed argument live across a 16-word call. An
    # earlier, non-borrowed argument overlaps even in the adjacent control.
    params = ["other:slice", *(f"p{i}:u64" for i in range(14)), "borrow v:slice"]
    wide = source.replace("borrow v: slice", ", ".join(params))
    for pos, mark, trace in [(16, "@", b"65\n33\n1\n"), (24, "", b"0\n0\n1\n")]:
        args = ["packed_slice(16, 1)", *(str(i) for i in range(14)), f"packed_slice({pos}, 1)"]
        call = mark + "finish(" + ", ".join(args) + ")"
        yield f"wide-{pos}", wide.replace("finish(packed_slice(16, 1))", call), trace


def prefixes():
    # Add one byte in the caller and one during argument evaluation.
    # A decoy position and capacity in finish must not replace the caller's.
    for name, output, data in local.outputs():
        payload = b"!A" + data
        n = len(payload)
        size = (n + 1) * 8
        for mode, cap, index in [("last", n, n * 8 - 1), ("adjacent", n + 1, n * 8), ("overflow", n - 1, 0)]:
            memory = bytearray([255]) * size
            if n <= cap:
                memory[:n * 8] = b"".join(c.to_bytes(8, "little") for c in payload)
                end = f"expect(capture_end(),{n});"
            else:
                end = "failed(capture_end(),27);"
            mark = "@" if memory[index] != 255 else ""
            yield f"{name}-{mode}", local.HEADER + f"""
fn main()->unit needs{{native,stdout}}{{
    let a=put_cell(0,513); let b=put_cell(1,3);
    for i in range({size}) {{let z=packed_set(wrap_add(64,i),255);}};
    let pos=8; let cap={cap};
    expect(capture_begin(pos,cap),0);
    write("!");
    borrow v=packed_slice({64+index},1);
    let before=value(slice_get(v,0));
    {mark}relay();
    let x=emit_byte(before); let y=emit_byte(value(slice_get(v,0)));
    expect(packed_write(64,{size}),{size})
}}
fn relay()->unit needs{{native,stdout}}{{finish(emit_byte(65))}}
private fn finish(pos:u64)->unit needs{{native,stdout}}{{
    let cap=0;
    {output}
    {end}
}}
""", bytes([255, memory[index]]) + memory


def examples():
    start = local.BEGIN + 'write("!");'
    read = "print(value(slice_get(v,0)))"
    loan = local.LOAN
    close = 'fn close()->result needs{native,stdout}{capture_end()}\n'
    end = "expect(close(),1);"
    hit = "expect(@close(),1);"
    yield "caller", start + loan + hit + read, close, b"33\n"
    yield "early-loan", loan + start + hit + read, close, b"33\n"
    yield "nested-caller", start + loan + "failed(capture_begin(9,1),16);" + hit + read, close, b"33\n"
    yield "nested-other", loan + "expect(capture_begin(9,1),0);failed(capture_begin(8,1),16);" + \
        'write("!");' + end + read, close, b"0\n"
    yield "inactive", loan + "failed(close(),9);" + read, close, b"0\n"
    yield "invalid", loan + 'failed(capture_begin(8,4194304),22);write("!");failed(close(),9);' + read, close, b"!0\n"
    yield "empty", loan + local.BEGIN + 'write("");expect(close(),0);' + read, close, b"0\n"
    yield "zero-capacity", loan + 'expect(capture_begin(8,0),0);write("!");failed(close(),27);' + read, close, b"0\n"
    yield "empty-view", start + "borrow v=packed_slice(64,0);" + end + "print(cell(8))", close, b"33\n"
    yield "expired", start + "if true {" + loan + "};" + end + "print(cell(8))", close, b"33\n"
    yield "earlier-end", start + end + loan + "failed(close(),9);" + read, close, b"33\n"
    yield "restart", loan + local.BEGIN + 'write("!!");failed(close(),27);' + start + hit + read, close, b"33\n"
    yield "skipped", loan + start + "if false {" + end + "};", close, b""
    yield "unknown-start", loan + 'expect(capture_begin(cell(0),1),0);write("!");' + end + read, close, b"0\n"
    yield "unknown-size", loan + start + "failed(long(),27);" + read, \
        'fn long()->result needs{native,stdout}{write(cell(1));capture_end()}', b"0\n"
    yield "conditional", loan + start + "failed(long(),27);" + read, \
        'fn long()->result needs{native,stdout}{if true {write("!")};capture_end()}', b"0\n"
    yield "deferred", loan + start + "failed(long(),27);" + read, """
fn append(n:u64,s:u64)->result needs{stdout}{write("!");ok(n)}
fn long()->result needs{native,stdout}{expect(run(defer(append,0),1),0);capture_end()}
""", b"0\n"
    yield "exit", loan + start + end, \
        "fn close()->result needs{native,stdout}{process_exit(0);capture_end()}", b""
    yield "first-only", loan + start + "@double();" + read, """
fn double()->unit needs{native,stdout}{
    expect(capture_end(),1);expect(capture_begin(9,1),0);write("x");expect(capture_end(),1)
}
""", b"33\n"
    yield "reopen", (loan + "expect(capture_begin(9,1),0);reopen();failed(capture_begin(8,1),16);"
                     'write("!");' + local.END + read), """
fn reopen()->unit needs{native,stdout}{expect(capture_end(),0);expect(capture_begin(9,1),0)}
""", b"0\n"
    yield "try", loan + start + "failed(skip(err(3)),3);process_exit(0)", """
fn skip(r:result)->result needs{native,stdout}{let n=try r; capture_end()}
""", b""
    yield "late-parameter", start + "observe(packed_slice(64,1),value(close()))", close + \
        "fn observe(borrow v:slice,n:u64)->unit needs{native,stdout}{print(value(slice_get(v,0)))}", b"33\n"
    yield "store-first", loan + "@store();" + read, \
        "fn store()->unit needs{native,stdout}{failed(capture_end(),9);let z=packed_set(64,66);}", b"66\n"
    yield "copy-first", "let z=packed_set(0,66);" + loan + "@store();" + read, \
        "fn store()->unit needs{native,stdout}{let n=packed_copy(64,0,1);failed(capture_end(),9)}", b"66\n"
    yield "pair-first", "let s=packed_slice(64,1); ~pair(s,s)", """
fn compare(borrow v:slice,out:slice)->unit{}
fn pair(x:slice,y:slice)->unit needs{native,stdout}{compare(x,y);failed(capture_end(),9)}
""", b""


def programs():
    yield from witnesses()
    yield from prefixes()
    for name, body, helper, trace in examples():
        yield name, local.HEADER + "fn main()->unit needs{native,stdout}{" + body + "}\n" + helper, trace


def capacity(compiler, host, tmp):
    # The incoming count needs 23 bits at the full workspace size. Hold
    # all 64 loans open, fill the descriptors and use the last call frame.
    tiny = tmp / "tiny.oil"
    tiny.write_text("fn main()->unit{}")
    report = json.loads(checks.run(*compiler, "check", "--json", tiny).stdout)
    builtins = report["tokenSlots"] - report["tokens"] - 1
    count = 16384 - builtins - local.HEADER.count("fn ") - 2
    pad = "".join(f"fn pad{i}()->unit{{}}\n" for i in range(count))
    loans = "".join(f"borrow b{i}=packed_slice(33554424,1);" for i in range(63))
    for n, marker, after in [(4194303, "", 65), (4194304, "@", 0)]:
        call = "(" * 507 + marker + "finish(0)" + ")" * 507
        source = pad + local.HEADER + f"""
fn finish(x:u64)->u64 needs{{native,stdout}}{{
    expect(packed_write(0,{n}),{n}); value(capture_end())
}}
fn main()->unit needs{{native,stdout}}{{
    if packed_set(33554431,65)!=65 {{process_exit(3)}};
    {loans}
    borrow last=packed_slice(33554431,1);
    expect(capture_begin(0,4194304),0);
    print({call});
    print(value(slice_get(last,0)))
}}
"""
        path = tmp / f"capacity-{n}.oil"
        errors = checks.decisions(compiler, path, source)
        checks.images(compiler, host, path, errors, output=f"{n}\n{after}\n".encode())


def recovery(compiler, tmp):
    # A rejected body must not publish its end or leak its pending output.
    path = tmp / "recovery.oil"
    source = local.HEADER + """
fn broken()->bool needs{native,stdout}{write("!");value(capture_end())}
fn pending()->bool needs{native,stdout}{write("!");0}
fn finish()->unit needs{native,stdout}{expect(capture_end(),0)}
fn arity()->unit needs{native,stdout}{finish(1)}
fn effect()->unit{finish()}
fn clear()->unit needs{native,stdout}{borrow v=packed_slice(64,1);expect(capture_begin(8,1),0);finish()}
fn main()->unit needs{native,stdout}{borrow v=packed_slice(64,1);expect(capture_begin(8,1),0);write("!");finish()}
"""
    path.write_text(source)
    expected = [("return type mismatch", source.index("broken(")),
                ("return type mismatch", source.index("pending(")),
                ("invalid arguments", source.index("finish(1)")),
                ("missing effect", source.index("finish()", source.index("fn effect")))]
    for strict in [(), (checks.STRICT,)]:
        if strict:
            expected.append((checks.OVERLAP, source.rindex("finish()")))
        for flags in [(), ("--must-use",)]:
            rows = checks.check(compiler, path, flags=strict + flags)
            assert [(r["message"], r["byte"]) for r in rows] == expected, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    runners, _ = checks.hosts()
    if not __debug__ or not sys.platform.startswith("linux"):
        parser.error("requires Linux with Python assertions enabled")
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    cases = list(programs())
    assert len({name for name, _, _ in cases}) == len(cases)
    for host, runner in runners.items():
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                checks.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            rejected = 0
            for name, source, trace in cases:
                path = tmp / f"{name}.oil"
                errors = checks.decisions(compiler, path, source)
                checks.images(compiler, host, path, errors, output=trace)
                rejected += len(errors)
            capacity(compiler, host, tmp)
            recovery(compiler, tmp)
            print(f"{host} verified {len(cases)+2} ordinary executions, {len(cases)+1-rejected} strict executions, "
                  f"{rejected+1} exact rejections, full capacity and recovery", flush=True)


if __name__ == "__main__":
    main()
