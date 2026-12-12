"""Check the committed cells of helper-owned captures on both Linux hosts."""
import argparse
from importlib import import_module
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
checks = import_module("helper-loans.verify")
local = import_module("capture-loans.verify")
edge = import_module("capture-edge.programs")


def witnesses():
    # The original probes allow either site. Require the actual invocation.
    names = {"limit.helper-capture", "limit.borrow-param-capture"}
    for case in edge.limit_cases():
        if case.name in names:
            names.remove(case.name)
            marked = case.marked.replace("@capture_end()", "capture_end()")
            assert marked.count("@") == 1 and case.trace()[3]
            yield case.name, marked, case.expected_stdout()
    assert not names

    source = (HERE / "edit.oil").read_text()
    for base, mark, after in [(0, "", 65), (1, "@", 33), (2, "", 65)]:
        call = f"{mark}edit(alias, {base}, 0)"
        yield f"alias-{base}", source.replace("edit(alias, 1, 0)", call), f"65\n{after}\n1\n".encode()

    # Exercise the one-based parameter number 16 for each role. The first
    # argument is a mutable view of the destination even for the control.
    for role in range(3):
        params = ["other:slice", *(f"x{i}:u64" for i in range(12)), "borrow v:slice", "d:u64", "c:u64"]
        params[13 + role], params[-1] = params[-1], params[13 + role]
        for pos, mark, after in [(64, "@", 33), (72, "", 65)]:
            args = ["packed_slice(64,1)", *["0"] * 12, f"packed_slice({pos},1)", "8", "1"]
            args[13 + role], args[-1] = args[-1], args[13 + role]
            yield f"wide-{role}-{pos}", local.HEADER + f"""
fn main()->unit needs{{native,stdout}}{{
    let a=packed_set({pos},65);
    {mark}edit({','.join(args)})
}}
fn edit({','.join(params)})->unit needs{{native,stdout}}{{
    expect(capture_begin(d,c),0); write("!"); expect(capture_end(),1);
    print(value(slice_get(v,0)))
}}
""", f"{after}\n".encode()


def ranges():
    # Reorder both operands through a forward call with two accumulated
    # offsets. Observe the last changed byte and the first untouched byte.
    for name, operations, payload in local.outputs():
        n = len(payload)
        width = 8 * (n + 1)
        for mode, cap, index in [("last", n, 8 * n - 1), ("adjacent", n + 1, 8 * n), ("overflow", n - 1, 0)]:
            memory = bytearray([255]) * width
            if n <= cap:
                memory[:8 * n] = edge.commit_bytes(0, payload)[1]
                end = f"expect(capture_end(),{n});"
            else:
                end = "failed(capture_end(),27);"
            mark = "@" if memory[index] != 255 else ""
            yield f"{name}-{mode}", local.HEADER + f"""
fn main()->unit needs{{native,stdout}}{{
    let a=put_cell(0,513); let b=put_cell(1,3);
    for i in range({width}) {{let z=packed_set(wrap_add(64,i),255);}};
    borrow v=packed_slice({64 + index},1);
    let before=value(slice_get(v,0));
    {mark}relay({cap},5);
    let x=emit_byte(before); let y=emit_byte(value(slice_get(v,0)));
    expect(packed_write(64,{width}),{width})
}}
fn relay(size:u64,base:u64)->unit needs{{native,stdout}}{{
    let dest=wrap_add(base,1); let cap=size; commit(dest,cap)
}}
private fn commit(p:u64,c:u64)->unit needs{{native,stdout}}{{
    let offset=p;
    expect(capture_begin(wrap_add(offset,2),c),0);
    {operations}
    {end}
}}
""", bytes([255, memory[index]]) + memory


def controls():
    # Most calls exercise two summaries. Incoming and idle prefixes can
    # differ, and a busy or overflowing outer capture still owns the end.
    loan = local.LOAN
    read = "print(value(slice_get(v,0)))"
    write = 'write("!");'
    commit = local.BEGIN + write + local.END
    # Parameter loans start after evaluation of every argument. A
    # lexical loan can already be live in the last argument.
    for name, before, mark in [("early", loan, "@"), ("late", "", "")]:
        yield f"argument-{name}", local.HEADER + f"""
fn edit()->u64 needs{{native,stdout}}{{{commit}1}}
fn observe(borrow v:slice,n:u64)->unit needs{{native,stdout}}{{print(value(slice_get(v,0)))}}
fn main()->unit needs{{native,stdout}}{{{before}observe(packed_slice(64,1),{mark}edit())}}
""", b"33\n"

    for name, body, helper, trace in [
        ("expired", "if true {" + loan + "};edit();print(cell(8))", commit, b"33\n"),
        ("empty-view", "borrow v=packed_slice(64,0);edit();print(cell(8))", commit, b"33\n"),
        ("empty", loan + "edit();" + read, local.BEGIN + 'write("");expect(capture_end(),0);', b"0\n"),
        ("invalid", loan + "edit();" + read,
         'failed(capture_begin(8,4194304),22);write("!");failed(capture_end(),9);', b"!0\n"),
        ("restart", loan + "@edit();" + read, local.BEGIN + 'write("!!");failed(capture_end(),27);' + commit, b"33\n"),
        ("idle-prefix", loan + "@edit();" + read, 'write("X");' + commit, b"X33\n"),
        ("busy-disjoint", loan + "expect(capture_begin(9,1),0);edit();" + read,
         'failed(capture_begin(8,1),16);write("!");expect(capture_end(),1);', b"0\n"),
        ("busy-overlap", loan + local.BEGIN + "@edit();" + read,
         'failed(capture_begin(9,1),16);write("!");expect(capture_end(),1);', b"33\n"),
        ("busy-unknown-prefix", loan + "expect(capture_begin(9,2),0);edit();" + read,
         'write(cell(0));failed(capture_begin(8,1),16);write("!");expect(capture_end(),2);', b"0\n"),
        ("outer-overflow", loan + local.BEGIN + 'write("xx");edit();' + read,
         'failed(capture_begin(8,1),16);write("!");failed(capture_end(),27);', b"0\n"),
        ("incoming-prefix", loan + "expect(capture_begin(7,2),0);@edit();" + read,
         'write("X");failed(capture_begin(9,1),16);write("!");expect(capture_end(),2);', b"33\n"),
        ("unreachable", loan + "edit();", local.BEGIN + write + "process_exit(0);" + local.END, b""),
        ("skipped", loan + "edit();" + read, "if false {" + commit + "};", b"0\n"),
        ("store-first", loan + "@edit();" + read, "let a=packed_set(64,66);" + commit.replace("8,1", "9,1"), b"66\n"),
    ]:
        yield name, local.HEADER + "fn main()->unit needs{native,stdout}{" + body + \
            "}\nfn edit()->unit needs{native,stdout}{" + helper + "}", trace

    # A literal whose low bits look valid must not become a witness.
    for name, dest, cap in [("invalid-dest", 4294967304, 1), ("invalid-cap", 8, 4294967297),
                            ("outside", 8, 4194297), ("max", 18446744073709551615, 1)]:
        yield name, local.HEADER + f"""
fn edit(d:u64,c:u64)->unit needs{{native,stdout}}{{
    failed(capture_begin(d,c),22);write("!");failed(capture_end(),9)
}}
fn main()->unit needs{{native,stdout}}{{{loan}edit({dest},{cap});{read}}}
""", b"!0\n"

    # A symbolic capacity cannot establish a local overlap before the
    # caller supplies a concrete bound. Here the commit actually fails.
    yield "symbolic-overflow", local.HEADER + f"""
fn edit(c:u64)->unit needs{{native,stdout}}{{
    {loan}expect(capture_begin(8,c),0);write("!!");failed(capture_end(),27);{read}
}}
fn main()->unit needs{{native,stdout}}{{edit(1)}}
""", b"0\n"


def capacity():
    # Length and capacity both need bit 22 at the full workspace size.
    for n, marker, after in [(4194303, "", 65), (4194304, "@", 0)]:
        yield f"full-{n}", local.HEADER + f"""
fn edit(p:u64,c:u64)->unit needs{{native,stdout}}{{
    expect(capture_begin(p,c),0);
    expect(packed_write(0,{n}),{n});expect(capture_end(),{n})
}}
fn main()->unit needs{{native,stdout}}{{
    let z=packed_set(33554431,65); borrow last=packed_slice(33554431,1);
    {marker}edit(0,4194304);
    print(value(slice_get(last,0)))
}}
""", f"{after}\n".encode()


def recovery(compiler, tmp):
    path = tmp / "recovery.oil"
    source = local.HEADER + """
fn broken()->bool needs{native,stdout}{expect(capture_begin(8,1),0);write("!");value(capture_end())}
fn empty()->unit needs{native,stdout}{failed(capture_end(),9)}
fn clear()->unit needs{native,stdout}{borrow v=packed_slice(64,1);empty()}
fn edit()->unit needs{native,stdout}{expect(capture_begin(8,1),0);write("!");expect(capture_end(),1)}
fn effect()->unit{edit()}
fn arity()->unit needs{native,stdout}{edit(1)}
fn main()->unit needs{native,stdout}{borrow v=packed_slice(64,1);edit()}
"""
    path.write_text(source)
    expected = [("return type mismatch", source.index("broken(")),
                ("missing effect", source.index("edit()", source.index("fn effect"))),
                ("invalid arguments", source.index("edit(1)"))]
    for strict in [(), (checks.STRICT,)]:
        if strict:
            expected.append((checks.OVERLAP, source.rindex("edit()")))
        for extra in [(), ("--must-use",)]:
            rows = checks.check(compiler, path, flags=strict + extra)
            assert [(r["message"], r["byte"]) for r in rows] == expected, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    if not __debug__ or not sys.platform.startswith("linux"):
        parser.error("requires Linux with Python assertions enabled")
    runners, _ = checks.hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    cases = [*witnesses(), *ranges(), *controls(), *capacity()]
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
            recovery(compiler, tmp)
            print(f"{host} verified {len(cases)} ordinary executions, {len(cases)-rejected} strict executions, "
                  f"{rejected} exact rejections and recovery", flush=True)


if __name__ == "__main__":
    main()
