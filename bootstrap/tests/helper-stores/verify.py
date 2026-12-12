"""Check two straight-line stores through direct Oil helper calls on Linux."""
import argparse
from importlib import import_module
import json
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
checks = import_module("helper-loans.verify")
frames = import_module("loan-records.programs")
END = 1 << 25
MAX = (1 << 64) - 1
PAIR = """
fn relay(q:u64,x:u64,p:u64)->u64 needs{native}{both(p,wrap_add(q,1),x)}
fn both(a:u64,b:u64,x:u64)->u64 needs{native}{
    let first=packed_set(wrap_add(a,2),33);
    packed_set(wrap_add(b,2),x)
}
"""


def intervals(compiler, host, tmp):
    # The first write has a separate witness byte outside the oracle's
    # frame. Place each original interval second, then swap the operands
    # again in a forward-declared wrapper.
    helpers = []
    for op in checks.STORES:
        view = "s:slice," if op == "slice_put" else ""
        arg = "s," if view else ""
        helpers.append(f"""
fn outer_{op}({view}p:u64,x:u64)->u64 needs{{native}}{{both_{op}(x,{arg}p)}}
fn both_{op}(x:u64,{view}p:u64)->u64 needs{{native}}{{
    let first=packed_set(96,35);
    relay_{op}({arg}p,x)
}}
""")
    cases = [c for c in checks.cases() if c.op in checks.STORES]
    for overlap, size, total in [(False, 128, 3012), (True, 32, 2108)]:
        group = [c for c in cases if c.overlap == overlap]
        assert len(group) == total
        for i in range(0, len(group), size):
            batch = group[i:i + size]
            parts = [checks.HEADER]
            for c in batch:
                action, value = c.action()
                args = (f"packed_slice({c.dest},{c.count}),{c.index}" if c.op == "slice_put"
                        else str(c.dest))
                call = f"{'@' if overlap else ''}outer_{c.op}({args},{value})"
                old = f"let n = {action};"
                body = c.function()
                assert body.count(old) == 1
                parts.append(body.replace(old, f"let reset_first=packed_set(96,0); let n={call};"
                                               "if packed_get(96)!=35 {process_exit(6)};"))
            parts.extend(helpers)
            parts.extend(checks.helpers())
            parts.append("fn main()->unit needs{native,stdin,stdout}{")
            parts.extend(f"{c.name}();" for c in batch)
            path = tmp / f"interval-{overlap}-{i}.oil"
            errors = checks.decisions(compiler, path, "".join(parts) + "}\n")
            checks.images(compiler, host, path, errors, batch=batch)


def examples():
    # Require the original source bytes and the diagnostic at relay.
    for p in (13, 17, 18):
        name = f"multi.{p}"
        proc = checks.run(TESTS / "helper-chains/verify.sh", "--emit", name)
        assert proc.returncode == 0 and not proc.stderr, proc
        before, call, after = proc.stdout.decode().partition(f"relay({p+1}, {p})")
        assert call and len(before) == 824
        source = before + ("@" if p != 18 else "") + call + after
        yield name, source, frames.Case(name, source, range(14, 18), p, b"!#").trace()

    def probe(name, call, writes, helpers=PAIR, expected=35, setup="", types=""):
        # Simulate all writes in order, including changes outside the loan.
        data = bytearray(frames.INITIAL)
        for start, payload in writes:
            data[start:start+len(payload)] = payload
        assert len(data) == 48
        trace = frames.INITIAL[14:18] + data[14:18] + data
        assert (trace[:4] != trace[4:8]) == any(m in call for m in "@~^")
        source = f"""{types}{frames.PRELUDE}{helpers}
fn main()->unit needs{{native,stdout}}{{
    for i in range(48) {{let init=packed_set(i,wrap_add(i,65));}};
    {setup}
    borrow v=packed_slice(14,4);
    sample(v);
    let n={call};
    if n!={expected} {{process_exit(4)}};
    sample(v);
    if value(packed_write(0,48))!=48 {{process_exit(5)}}
}}
"""
        return name, source, trace

    for a, b in [(13, 14), (17, 18), (13, 18), (14, 14), (18, 17)]:
        mark = "" if (a, b) == (13, 18) else "@"
        yield probe(f"offset-{a}-{b}", f"{mark}relay({b-3},35,{a-2})", [(a, b"!"), (b, b"#")])
    # A byte value and an address are distinct. Nested arguments must
    # execute once and keep the outer call's previously captured operands.
    yield probe("inner", "relay(15,@relay(11,35,11),10)", [(13, b"!"), (14, b"#"), (12, b"!"), (18, b"#")])
    yield probe("outer", "@relay(11,35,relay(16,35,11))", [(13, b"!"), (19, b"#"), (37, b"!"), (14, b"#")])
    yield probe("unknown-first", "@relay(11,35,cell(99))", [(2, b"!"), (14, b"#")])
    yield probe("unknown-second", "relay(cell(99),35,11)", [(13, b"!"), (3, b"#")])
    yield probe("unknown-value", "relay(15,packed_get(0),11)", [(13, b"!"), (18, b"A")], expected=65)
    for name, base, delta in [("sentinel", "wrap_sub(packed_get(0),62)", 15), ("wrapped", MAX, 19)]:
        yield probe(name, f"shift({base})", [(13, b"!"), (18, b"#")], f"""
fn shift(p:u64)->u64 needs{{native}}{{
    let first=packed_set(13,33);
    packed_set(wrap_add(p,{delta}),35)
}}
""")
    # A first store whose wrapped address lands back in bounds succeeds and
    # must not hide a real second-store overlap.
    yield probe("wrap-first-max", f"@wrap_max({MAX})", [(18, b"!"), (14, b"#")], """
fn wrap_max(p:u64)->u64 needs{native}{
    let first=packed_set(wrap_add(p,19),33);
    packed_set(14,35)
}
""")
    yield probe("wrap-first-cell", "@wrap_cell(wrap_sub(0,4194304))",
                [(0, b"\x00" * 8), (14, b"#")], """
fn wrap_cell(p:u64)->u64 needs{native}{
    let first=put_cell(wrap_add(p,4194304),0);
    packed_set(14,35)
}
""")
    slices = """
fn put(b:slice,x:u64,i:u64,a:slice)->result needs{native}{
    let _discard_first=slice_put(a,0,33);
    slice_put(b,i,x)
}
fn swap(i:u64,a:slice,b:slice,x:u64)->result needs{native}{put(b,x,i,a)}
"""
    for name, i, size, x, dest in [("valid", 1, 3, 255, 14), ("adjacent", 0, 3, 35, 13),
                                   ("empty", 1, 0, 35, None), ("index", 1, 1, 35, None),
                                   ("byte", 1, 3, 256, None)]:
        call = f"{'@' if dest == 14 else ''}swap({i},packed_slice(12,1),packed_slice(13,{size}),{x})"
        writes = [(12, b"!")]
        if dest is not None:
            writes.append((dest, bytes([x])))
        yield probe("slice-" + name, "match " + call + "{ok(n){n}err(e){e}}",
                    writes, slices, 34 if dest is None else x)
    yield probe("slice-first", "value(@swap(0,packed_slice(17,1),packed_slice(18,1),35))",
                [(17, b"!"), (18, b"#")], slices)
    yield probe("slice-error-first", "value(@swap(0,packed_slice(14,0),packed_slice(17,1),35))",
                [(17, b"#")], slices)
    # Pair summaries retain separate writer origins for reordered double
    # slice_put helpers and keep precedence over store summaries.
    pair_helpers = """
fn put_both(a:slice,b:slice)->result needs{native}{
    let _discard_first=slice_put(a,0,33);
    slice_put(b,0,35)
}
fn guard(r:slice,x:slice,y:slice)->result needs{native}{
    borrow w=r;
    put_both(y,x)
}
"""
    yield probe("pair-second-hit",
                "value(@guard(packed_slice(14,4),packed_slice(15,1),packed_slice(12,1)))",
                [(12, b"!"), (15, b"#")], pair_helpers)
    yield probe("pair-disjoint",
                "value(guard(packed_slice(14,4),packed_slice(13,1),packed_slice(12,1)))",
                [(12, b"!"), (13, b"#")], pair_helpers)
    yield probe("pair-alias", "value(~guard(s,s,packed_slice(12,1)))",
                [(12, b"!"), (14, b"#")], pair_helpers, setup="let s=packed_slice(14,4);")
    # Returned enum-slice wrappers (tag 128) must not be treated as stores.
    enum_type = "enum Boxed { View(slice), Empty(u64) }\n"
    enum_helpers = """
fn wrap_view(s:slice)->Boxed { Boxed.View(s) }
fn use_enum(s:slice,p:u64)->u64 needs{native}{
    let b=wrap_view(s);
    let a=packed_set(13,33);
    packed_set(p,35)
}
"""
    for p in (14, 18):
        yield probe(f"enum-{p}", f"{'@' if p == 14 else ''}use_enum(packed_slice(14,4),{p})",
                    [(13, b"!"), (p, b"#")], enum_helpers, types=enum_type)
    yield probe("eager", "@eager(14,13)", [(13, b"!"), (14, b"#")], """
fn last(a:u64,b:u64)->u64{b}
fn eager(b:u64,a:u64)->u64 needs{native}{last(packed_set(a,33),packed_set(b,35))}
""")
    yield probe("copy-priority", "@copy_first(14)", [(11, b"a"), (12, b"!"), (14, b"#")], """
fn copy_first(p:u64)->u64 needs{native}{
    let copied=packed_copy(11,32,1);
    let a=packed_set(12,33);
    packed_set(p,35)
}
""")
    handler = """
fn handler(p:u64,x:u64,q:u64)->result needs{native}{
    let n=packed_set(p,33);
    ok(packed_set(q,x))
}
"""
    for q in (14, 18):
        yield probe(f"handler-{q}", f"value({'@' if q == 14 else ''}run(plan,35,{q}))",
                    [(13, b"!"), (q, b"#")], handler, setup="let plan=defer(handler,13);")
    # A first candidate survives a skipped second and the two-slot limit.
    controls = """
fn conditional(flag:bool)->u64 needs{native}{
    let a=packed_set(13,33); if flag {packed_set(14,35)} else {35}
}
fn early(r:result)->result needs{native}{
    let a=packed_set(13,33); let b=try r; ok(packed_set(14,35))
}
fn three(a:u64,b:u64)->u64 needs{native}{
    let x=packed_set(a,33); let y=packed_set(b,35); packed_set(20,37)
}
"""
    yield probe("branch", "conditional(false)", [(13, b"!")], controls)
    yield probe("early", "match early(err(35)){ok(n){n}err(e){e}}", [(13, b"!")], controls)
    for a, b in [(14, 18), (13, 17)]:
        yield probe(f"three-{a}", f"@three({a},{b})", [(a, b"!"), (b, b"#"), (20, b"%")], controls, 37)


def parameters():
    # No lexical loan in main. Exercise opposite ends of a 16-parameter
    # signature (including 1-based slot 16 for dest, value and slice view).
    for borrow_slot, dest_slot, val_slot in [(0, 14, 15), (15, 0, 1)]:
        params = [f"p{i}:u64" for i in range(16)]
        params[borrow_slot] = "borrow v:slice"
        for dest, hit in [(14, True), (18, False)]:
            args = ["13"] * 16
            args[borrow_slot] = "packed_slice(14,4)"
            args[dest_slot] = str(dest)
            args[val_slot] = "35"
            data = bytearray(frames.INITIAL)
            data[13] = 33
            data[dest] = 35
            trace = frames.INITIAL[14:18] + data[14:18] + data
            source = f"""{frames.PRELUDE}
fn wide({','.join(params)})->unit needs{{native,stdout}}{{
    sample(v);
    let a=packed_set(13,33);
    let b=packed_set(p{dest_slot},p{val_slot});
    if a!=33 || b!=35 {{process_exit(4)}};
    sample(v)
}}
fn main()->unit needs{{native,stdout}}{{
    for i in range(48) {{let init=packed_set(i,wrap_add(i,65));}};
    {'@' if hit else ''}wide({','.join(args)});
    if value(packed_write(0,48))!=48 {{process_exit(5)}}
}}
"""
            yield f"wide-u64-{borrow_slot}-{dest}", source, trace

    # Slice parameter at slot 16 (index 15) in the second store of double_store.
    params = [f"p{i}:u64" for i in range(15)] + ["s:slice"]
    for start, hit in [(14, True), (18, False)]:
        args = ["13"] * 15 + [f"packed_slice({start},2)"]
        data = bytearray(frames.INITIAL)
        data[13] = 33
        data[start + 1] = 35
        trace = frames.INITIAL[14:18] + data[14:18] + data
        source = f"""{frames.PRELUDE}
fn wide_slice({','.join(params)})->result needs{{native}}{{
    let a=packed_set(p0,33);
    slice_put(s,1,35)
}}
fn main()->unit needs{{native,stdout}}{{
    for i in range(48) {{let init=packed_set(i,wrap_add(i,65));}};
    borrow v=packed_slice(14,4);
    sample(v);
    let n=value({'@' if hit else ''}wide_slice({','.join(args)}));
    if n!=35 {{process_exit(4)}};
    sample(v);
    if value(packed_write(0,48))!=48 {{process_exit(5)}}
}}
"""
        yield f"wide-slice-{start}", source, trace


def exits(compiler, host, tmp):
    # A terminating first store or direct process_exit stops before a
    # later overlapping write. Strict checking must not reject these calls,
    # and both modes must emit identical binaries that exit as expected.
    helpers = f"""
fn direct_oob()->u64 needs{{native}}{{let a=packed_set({END},33); packed_set(14,35)}}
fn direct_byte()->u64 needs{{native}}{{let a=packed_set(13,256); packed_set(14,35)}}
fn direct_word()->u64 needs{{native}}{{let a=packed_put_word({END-7},0); packed_set(14,35)}}
fn direct_cell()->u64 needs{{native}}{{let a=put_cell(4194304,0); packed_set(14,35)}}
fn param_dest(p:u64)->u64 needs{{native}}{{let a=packed_set(p,33); packed_set(14,35)}}
fn param_shift(p:u64)->u64 needs{{native}}{{let a=packed_set(wrap_add(p,1),33); packed_set(14,35)}}
fn param_byte(x:u64)->u64 needs{{native}}{{let a=packed_set(13,x); packed_set(14,35)}}
fn param_cell(p:u64)->u64 needs{{native}}{{let a=put_cell(wrap_add(p,4194304),0); packed_set(14,35)}}
fn exit_first()->u64 needs{{native}}{{process_exit(7); packed_set(14,35)}}
fn exit_second()->u64 needs{{native}}{{let a=packed_set(13,33); process_exit(7); packed_set(14,35)}}
fn branch_oob(flag:bool)->u64 needs{{native}}{{
    let ignored=if flag {{packed_set({END},33)}} else {{0}};
    packed_set(14,35)
}}
"""
    cases = [
        ("direct-oob", "direct_oob()", 2),
        ("direct-byte", "direct_byte()", 2),
        ("direct-word", "direct_word()", 2),
        ("direct-cell", "direct_cell()", 2),
        ("param-oob", f"param_dest({END})", 2),
        ("param-max", f"param_dest({MAX})", 2),
        ("param-shift-oob", f"param_shift({END-1})", 2),
        ("param-byte-oob", "param_byte(256)", 2),
        ("param-cell-oob", "param_cell(0)", 2),
        ("exit-first", "exit_first()", 7),
        ("exit-second", "exit_second()", 7),
        ("branch-oob", "branch_oob(true)", 2),
    ]
    for name, call, status in cases:
        path = tmp / f"exit-{name}.oil"
        program = f"""{helpers}
fn main()->unit needs{{native,stdout}}{{
    borrow v=packed_slice(14,4);
    print(slice_len(v));
    print({call})
}}
"""
        assert not checks.decisions(compiler, path, program), name
        for mode, flags in [("plain", []), ("strict", [checks.STRICT])]:
            image = path.with_suffix("." + mode)
            side = image.with_suffix("." + mode + ".map")
            p = checks.run(*compiler, "build", "--must-use", *flags, "--map", side,
                           path, "-o", image, "--target", host)
            assert p.returncode == 0 and not p.stdout and not p.stderr, (name, p)
            run = checks.run(*compiler[:-1], image)
            assert run.returncode == status and run.stdout == b"4\n" and not run.stderr, (name, run)
            if flags:
                assert (image.read_bytes(), side.read_bytes()) == ordinary, name
            else:
                ordinary = image.read_bytes(), side.read_bytes()

    # A valid overlapping store BEFORE process_exit still executes and must
    # still be rejected by strict checking.
    before_exit = tmp / "exit-after-overlap.oil"
    src = """fn mut_then_exit()->u64 needs{native}{let a=packed_set(14,33); process_exit(7); 0}
fn main()->unit needs{native,stdout}{
    borrow v=packed_slice(14,4);
    print(@mut_then_exit())
}
"""
    issues = checks.decisions(compiler, before_exit, src)
    assert len(issues) == 1, issues
    return len(cases) + 1


def capacity(compiler, host, tmp):
    # Fill all 16,384 descriptors, 64 loans and 512 frames together. Use
    # concrete slices spanning the full 26-bit length and 25-bit top base
    # in both halves of a double_store summary.
    tiny = tmp / "tiny.oil"
    tiny.write_text("fn main()->unit{}")
    report = json.loads(checks.run(*compiler, "check", "--json", tiny).stdout)
    builtins = report["tokenSlots"] - report["tokens"] - 1
    pad = "".join(f"fn pad{i}()->unit{{}}\n" for i in range(16384 - builtins - 5))
    loans = "".join(f"borrow b{i}=packed_slice(0,1);" for i in range(63))
    helpers = f"""
fn inner(p:u64)->result needs{{native}}{{
    let _discard_first=slice_put(packed_slice(0,{END}),2,33);
    slice_put(packed_slice({END-2},2),p,66)
}}
fn outer(p:u64)->result needs{{native}}{{inner(p)}}
"""
    prefix = pad + frames.PRELUDE + helpers + f"""
fn main()->unit needs{{native,stdout}}{{
    if packed_set({END-2},67)!=67 || packed_set({END-1},65)!=65 {{process_exit(3)}};
    {loans}
    borrow last=packed_slice({END-1},1);
    sample(last);
"""
    for idx, marker, after in [(0, "", b"A"), (1, "@", b"B")]:
        call = "(" * 506 + f"{marker}outer({idx})" + ")" * 506
        path = tmp / f"full-{idx}.oil"
        errors = checks.decisions(compiler, path, prefix + f"print(value({call})); sample(last)}}")
        checks.images(compiler, host, path, errors, output=b"A66\n" + after)


def recovery(compiler, tmp):
    # A rejected body must not publish its candidate. Arity and effects
    # take priority, and a later valid double-store call still reports.
    path = tmp / "recovery.oil"
    source = """fn pair(a:u64,b:u64)->u64 needs{native}{let first=packed_set(a,33); packed_set(b,35)}
fn wrong(a:u64)->bool needs{native}{let first=packed_set(13,33); packed_set(a,35)}
fn harmless(a:u64)->u64 needs{native}{packed_get(a)}
fn arity()->unit needs{native}{borrow v=packed_slice(14,4);let n=pair(13);}
fn effect()->unit{borrow v=packed_slice(14,4);let n=pair(13,14);}
fn main()->unit needs{native}{borrow v=packed_slice(14,4);let a=harmless(15);let b=pair(13,14);}
"""
    path.write_text(source)
    expected = [("return type mismatch", source.index("wrong(")),
                ("invalid arguments", source.index("pair(13)")),
                ("missing effect", source.index("pair(13,14)"))]
    for strict in [(), (checks.STRICT,)]:
        if strict:
            expected.append((checks.OVERLAP, source.rindex("pair(")))
        for flags in [(), ("--must-use",)]:
            rows = checks.check(compiler, path, flags=strict + flags)
            assert [(r["message"], r["byte"]) for r in rows] == expected, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?", help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    runners, _ = checks.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 for --both")
    native = next(host for host, runner in runners.items() if not runner)
    cases = [*examples(), *parameters()]
    assert len({name for name, _, _ in cases}) == len(cases)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                checks.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            changed = 0
            for name, source, trace in cases:
                changed += trace[:4] != trace[4:8]
                path = tmp / f"{name}.oil"
                issues = checks.decisions(compiler, path, source)
                checks.images(compiler, host, path, issues, output=trace)
            exit_checks = exits(compiler, host, tmp)
            intervals(compiler, host, tmp)
            capacity(compiler, host, tmp)
            recovery(compiler, tmp)
            print(f"{host} verified {changed} changed loans, {len(cases)-changed} stable controls, "
                  f"{exit_checks} exit-path cases, 5120 second-store intervals, capacity and error recovery",
                  flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    main()
