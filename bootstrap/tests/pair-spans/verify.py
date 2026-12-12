"""Check the written byte behind strict parameter pairs on Linux."""
import argparse
from importlib import import_module
from itertools import combinations
import json
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
checks = import_module("helper-loans.verify")
intervals = import_module("loan-intervals.programs")
ownership = import_module("ownership-probes.programs")

# The read and write have different origins even when their bytes coincide.
# Reverse the pair and move the scalar index in the forwarding call.
EDIT = f"""
fn relay(i:u64, dst:result<slice,u64>, src:slice)->unit needs{{native,stdout}}{{
    edit(src,dst,i)
}}
fn edit(src:slice, dst:result<slice,u64>, index:u64)->unit needs{{native,stdout}}{{
    match dst {{
        ok(out) {{
            borrow v=src;
            {intervals.SAMPLE}
            let n=value(slice_put(out,index,33));
            if n!=33 {{process_exit(4)}};
            {intervals.SAMPLE}
        }}
        err(e) {{process_exit(5)}}
    }}
}}
"""


def boundaries(compiler, host, tmp):
    # Reuse the direct store oracle, including empty reads and both ends
    # of the workspace. A descriptor can overlap while its index is clear.
    cases = [c for c in intervals.cases() if c.op == "slice_put"]
    for changed, size in [(True, 32), (False, 128)]:
        group = [c for c in cases if c.overlap == changed]
        for i in range(0, len(group), size):
            batch = group[i:i + size]
            parts = [intervals.HEADER]
            for c in batch:
                parts.append(f"""
fn {c.name}()->unit needs{{native,stdout}}{{
    reset({c.base},{intervals.FRAME});
    let dst:result<slice,u64>=ok(packed_slice({c.dest},{c.count}));
    {'@' if changed else ''}relay({c.index},dst,packed_slice({c.loan.start},{len(c.loan)}));
    let sent=value(packed_write({c.base},{intervals.FRAME}));
}}
""")
            parts.extend((EDIT, "fn main()->unit needs{native,stdout}{"))
            parts.extend(f"{c.name}();" for c in batch)
            path = tmp / f"interval-{changed}-{i}.oil"
            errors = checks.decisions(compiler, path, "".join(parts) + "}\n")
            checks.images(compiler, host, path, errors, batch=batch)
    return sum(c.overlap for c in cases), sum(not c.overlap for c in cases)


def examples():
    # Require the exact call and diagnostic for the three original witnesses.
    names = {"same": "~", "overlap": "@", "disjoint": ""}
    for c in ownership.cases():
        if c.name.startswith("slice.result-"):
            before, marker, after = c.program().rpartition("@")
            assert marker and after.startswith("edit(")
            mark = names.pop(c.name.split("-")[-1])
            yield c.name, before.replace("@", "") + mark + after, c.trace()
    assert not names

    # A known non-slice arm must never contribute its numeric payload as a span.
    helpers = ownership.PRELUDE + """
fn put(dst:slice, i:u64)->result needs{native}{slice_put(dst,i,33)}
fn pair(a:slice, b:slice)->unit needs{native,stdout}{
    borrow v=a; sample(v); let n=value(put(b,0)); sample(v)
}
fn reverse(b:result<u64,slice>, a:result<slice,u64>, i:u64)->unit needs{native,stdout}{
    match a {
        ok(src) {
            borrow v=src;
            match b {
                err(dst) { sample(v); let _discard_n=slice_put(dst,wrap_add(i,1),33); }
                ok(n) { sample(v) }
            };
            sample(v)
        }
        err(e) { let _discard_unused=b; print(e) }
    }
}
fn after(src:slice, dst:slice)->unit needs{native,stdout}{
    if true {borrow v=src; sample(v); sample(v)};
    let n=value(slice_put(dst,0,33));
}
fn both(a:slice,b:slice,c:slice,d:slice)->unit needs{native,stdout}{
    pair(a,b); pair(c,d)
}
"""
    main = """fn main()->unit needs{native,stdout}{
    for i in range(48) {let init=packed_set(i,wrap_add(i,65));};
    let s=packed_slice(14,4);
"""
    stable = b"OPQROPQR"
    first = b"OPQR!PQR"
    last = b"OPQROPQ!"
    for name, call, trace in [
        ("fresh-second", "@pair(s,packed_slice(14,4))", first),
        ("fresh-first", "@pair(packed_slice(14,4),s)", first),
        ("last", "@pair(s,subslice(packed_slice(12,8),5,2))", last),
        ("before", "pair(s,packed_slice(13,4))", stable),
        ("ended", "after(s,s)", stable),
        ("error-writer", "@reverse(err(packed_slice(13,5)),ok(s),0)", first),
        ("offset", "@reverse(err(packed_slice(13,6)),ok(s),3)", last),
        ("adjacent", "reverse(err(packed_slice(13,6)),ok(s),4)", stable),
        ("outside", "reverse(err(packed_slice(13,1)),ok(s),0)", stable),
        ("empty", "reverse(err(packed_slice(13,0)),ok(s),0)", stable),
        ("no-writer", "reverse(ok(60129542148),ok(s),0)", stable),
        ("no-reader", "reverse(err(packed_slice(13,6)),err(42),0)", b"42\n"),
        ("alias", "~reverse(err(s),ok(s),0)", b"OPQRO!QR"),
        ("multi-root", "let t=packed_slice(14,4); ~pair(s,if true {t} else {s})", first),
        ("two", "@both(s,packed_slice(18,4),s,packed_slice(17,4))", stable + last),
        ("no-cross", "both(s,packed_slice(18,4),packed_slice(18,4),s)", stable + b"!TUV!TUV"),
        ("precedence", "~both(s,packed_slice(14,4),s,s)", first + b"!PQR!PQR"),
        ("nested", "pair(s,if true {pair(s,packed_slice(18,4)); packed_slice(18,4)}"
                   " else {packed_slice(18,4)})", stable * 2),
        ("inner", "pair(if true {@pair(s,packed_slice(14,4)); s} else {s},packed_slice(18,4))",
         first + b"!PQR!PQR"),
        ("high-root", "".join(f"let p{i}=0;" for i in range(62)) +
         "let t=packed_slice(14,4); ~pair(t,t)", first),
    ]:
        yield name, helpers + main + call + "}", trace


def all_pairs(compiler, tmp):
    # Force all 120 original bits and both direction masks in one row.
    # Only the selected endpoints overlap in each independent caller.
    pairs = list(combinations(range(16), 2))
    signature = ",".join(f"p{i}:slice" for i in range(16))
    calls = "".join(f"pair(p{i},p{j});" for i, j in pairs)
    header = ("fn pair(a:slice,b:slice)->unit needs{native}{borrow v=a;let _discard_n=slice_put(b,0,33);}"
              f"fn wide({signature})->unit needs{{native}}{{{calls}}}fn main()->unit{{}}")
    for start in range(0, len(pairs), 30):
        parts = [header]
        for i, j in pairs[start:start + 30]:
            args = ",".join(f"packed_slice({i if k == j else k},1)" for k in range(16))
            parts.append(f"fn test{i}_{j}()->unit needs{{native}}{{@wide({args})}}")
        checks.decisions(compiler, tmp / f"pairs-{start}.oil", "".join(parts))


def recovery(compiler, tmp):
    # A rejected body must not leave a pending pair in the next descriptor.
    # Arity and effect diagnostics still take priority over a possible store.
    source = """fn bad(a:slice,b:slice)->bool needs{native}{borrow v=a; slice_put(b,0,33)}
fn idle(a:slice,b:slice)->unit needs{native}{}
fn edit(a:slice,b:slice)->result needs{native}{borrow v=a; slice_put(b,0,33)}
fn arity()->unit needs{native}{let _discard_n=edit(packed_slice(0,1));}
fn effect()->unit{let _discard_n=edit(packed_slice(0,1),packed_slice(0,1));}
fn main()->unit needs{native}{
    idle(packed_slice(0,1),packed_slice(0,1));
    let _discard_n=edit(packed_slice(0,1),packed_slice(0,1));
}
"""
    path = tmp / "recovery.oil"
    path.write_text(source)
    expected = [("return type mismatch", source.index("bad(")),
                ("invalid arguments", source.index("edit(packed_slice")),
                ("missing effect", source.index("edit(packed_slice(0,1),"))]
    for strict in [(), (checks.STRICT,)]:
        if strict:
            expected.append((checks.OVERLAP, source.rindex("edit(")))
        for flags in [(), ("--must-use",)]:
            issues = checks.check(compiler, path, flags=strict + flags)
            assert [(r["message"], r["byte"]) for r in issues] == expected, issues


def capacity(compiler, host, tmp):
    # Last user summary before main. Exercise the high index and root bits
    # in a deeply nested call, with the 64th local as the last argument.
    tiny = tmp / "tiny.oil"
    tiny.write_text("fn main()->unit{}")
    report = json.loads(checks.run(*compiler, "check", "--json", tiny).stdout)
    builtins = report["tokenSlots"] - report["tokens"] - 1
    pad = "".join(f"fn pad{i}()->unit{{}}\n" for i in range(16384 - builtins - 2))
    locals_ = "".join(f"let pad{i}=0;" for i in range(62))
    end = intervals.END
    for index, marker, after in [(end - 1, "@", b"33"), (end - 2, "", b"65")]:
        source = pad + f"""
fn last(src:slice, dst:slice)->unit needs{{native,stdout}}{{
    borrow v=src;
    match slice_get(v,0){{ok(n){{print(n)}} err(e){{process_exit(3)}}}};
    let _discard_write=slice_put(dst,{index},33);
    match slice_get(v,0){{ok(n){{print(n)}} err(e){{process_exit(4)}}}}
}}
fn main()->unit needs{{native,stdout}}{{
    if packed_set({end-1},65)!=65 {{process_exit(5)}};
    {locals_}
    let a=packed_slice({end-1},1);
    let b=packed_slice(0,{end});
    {'('*508}{marker}last(a,b){')'*508}
}}
"""
        path = tmp / f"full-{index}.oil"
        errors = checks.decisions(compiler, path, source)
        checks.images(compiler, host, path, errors, output=b"65\n" + after + b"\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    runners, _ = checks.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 for --both")
    native = next(host for host, runner in runners.items() if not runner)
    tests = list(examples())
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                checks.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            for name, marked, trace in tests:
                path = tmp / f"{name}.oil"
                errors = checks.decisions(compiler, path, marked)
                checks.images(compiler, host, path, errors, output=trace)
            changed, stable = boundaries(compiler, host, tmp)
            all_pairs(compiler, tmp)
            recovery(compiler, tmp)
            capacity(compiler, host, tmp)
            print(f"{host} verified {len(tests)} examples, {changed} changed and {stable} stable intervals, "
                  "all 120 pairs, error recovery and the full descriptor table", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    main()
