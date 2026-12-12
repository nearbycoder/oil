"""Verify immutable parameter aliases through Linux helper calls."""
import argparse
from importlib import import_module
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
checks = import_module("helper-loans.verify")
frames = import_module("loan-records.programs")


def intervals(compiler, host, tmp):
    # Replace just the operation in each oracle program. Preserve its result
    # check, both samples and frame readback. Forward every operand by name.
    helpers = """
fn via_slice_put(s:slice,i:u64,x:u64)->result needs{native}{
    let dst:slice=s; let index=i; let byte=x; put(byte,dst,index)
}
fn put(x:u64,s:slice,i:u64)->result needs{native}{
    let out=s; let j=i; slice_put(out,j,x)
}
fn via_packed_copy(d:u64,s:u64,n:u64)->u64 needs{native}{
    let dst=d; let src=s; let count=n; packed_copy(dst,src,count)
}
"""
    for op in checks.STORES[:-1]:
        helpers += f"""
fn via_{op}(p:u64,x:u64)->u64 needs{{native}}{{
    let pos:u64=p; let dst=pos; let arg=x; store_{op}(arg,dst)
}}
fn store_{op}(x:u64,p:u64)->u64 needs{{native}}{{
    let dst=p; let arg=x; {op}(dst,arg)
}}
"""
    cases = [c for c in checks.cases() if c.op in (*checks.STORES, "packed_copy")]
    for changed, size, total in [(True, 32, 2318), (False, 128, 3477)]:
        group = [c for c in cases if c.overlap == changed]
        assert len(group) == total
        for i in range(0, total, size):
            batch = group[i:i + size]
            parts = [checks.HEADER]
            for c in batch:
                action, _ = c.action()
                call = action.replace(c.op + "(", ("@" if changed else "") + f"via_{c.op}(")
                body = c.function()
                assert body.count(action) == 1 and call != action
                parts.append(body.replace(action, call))
            parts.extend((helpers, "fn main()->unit needs{native,stdin,stdout}{"))
            parts.extend(f"{c.name}();" for c in batch)
            path = tmp / f"interval-{changed}-{i}.oil"
            errors = checks.decisions(compiler, path, "".join(parts) + "}\n")
            assert len(errors) == len(batch) * changed
            checks.images(compiler, host, path, errors, batch=batch)


def examples():
    # Require the original outer call site even when other chain cases
    # remain open. The shared suite can still measure those independently.
    for p in (14, 18):
        name = f"local-alias.{p}"
        proc = checks.run(TESTS / "helper-chains/verify.sh", "--emit", name)
        assert proc.returncode == 0 and not proc.stderr, proc
        before, call, after = proc.stdout.decode("ascii").partition(f"relay({p}, 33)")
        assert call
        yield frames.Case(name, before + "@" + call + after, range(14, 18), p, b"!")

    def probe(name, helpers, call, dest=18, data=b"!", expected=33):
        route = frames.Route("alias", helpers, "", frames.NEAR)
        return frames.probe(route, name, call, expected, dest, data)

    # Two +2 steps must contribute four even though they set the same bit.
    offsets = """
fn relay(decoy:u64,p:u64,x:u64)->u64 needs{native}{
    let a:u64=p; let b=wrap_add(a,2); let c=wrap_add(b,2);
    middle(x,wrap_add(c,1),decoy)
}
fn middle(x:u64,p:u64,decoy:u64)->u64 needs{native}{
    let dest=wrap_add(p,1); let byte=x; packed_set(dest,byte)
}
"""
    for p in (13, 14, 17, 18):
        yield probe(f"offset-{p}", offsets, f"@relay(16,{p-6},33)", p)
    # The record occupies two words but only one parameter position.
    for p in (14, 18):
        yield probe(f"range-{p}", """
record Pair(a:u64,b:u64);
fn relay(pair:Pair,p:u64[10..=20],x:u64)->u64 needs{native}{
    let a:u64[10..=20]=p; let dst=a; packed_set(dst,x)
}
""", f"@relay(Pair(15,16),{p},33)", p)
    yield probe("unknown", offsets, "@relay(16,wrap_sub(packed_get(0),53),33)")
    yield probe("wrapped", """
fn relay(p:u64)->u64 needs{native}{
    let a=p; let b=wrap_add(a,19); packed_set(b,33)
}
""", "@relay(18446744073709551615)")
    # Neither a bad index nor a rejected byte writes through the slice.
    writer = """
fn edit(s:slice,i:u64,x:u64)->result needs{native}{
    let out=s; let j=i; let index=wrap_add(j,1); let byte=x;
    slice_put(out,index,byte)
}
"""
    for i, x in [(0, 256), (4, 33)]:
        call = f"@edit(packed_slice(13,5),{i},{x})"
        yield probe(f"failed-{i}", writer,
                    f"match {call} {{ok(n){{process_exit(6); 0}} err(e){{e}}}}", 14, b"", 34)

    # Each decoy would overlap. A last read, returned field, fold result
    # or previous use of this slot cannot turn it into a destination.
    for name, expr in [
        ("then", "if flag {q} else {p}"),
        ("else", "if flag {p} else {q}"),
        ("fold", "fold i in range(1) with state=p {q}"),
        ("empty", "fold i in range(0) with state=q {p}"),
        ("field", "Pair(q,p).a"),
        ("return", "other(q,p)"),
        ("arithmetic", "wrap_sub(34,p)"),
    ]:
        helpers = f"""record Pair(a:u64,b:u64);
fn other(a:u64,b:u64)->u64{{a}}
fn choose(p:u64,q:u64,flag:bool)->u64 needs{{native}}{{
    if flag {{let old=p;}};
    let dst={expr}; let copy=dst; packed_set(copy,33)
}}
"""
        yield probe(name, helpers, f"@choose(16,18,{'false' if name == 'else' else 'true'})")
    yield probe("callback", """
fn other(a:u64,b:u64)->u64{18}
fn choose(wrap_add:fn(u64,u64)->u64,p:u64)->u64 needs{native}{
    let a=p; let dst=wrap_add(a,1); packed_set(dst,33)
}
""", "@choose(other,15)")
    yield probe("conditional", """
fn choose(p:u64,flag:bool)->u64 needs{native}{
    let dst=p; if flag {packed_set(dst,33)} else {33}
}
""", "@choose(16,false)", 16, b"")
    yield probe("subslice", """
fn choose(s:slice)->u64 needs{native}{
    let alias=s; let dst=subslice(alias,4,1); value(slice_put(dst,0,33))
}
""", "@choose(packed_slice(14,5))")
    yield probe("earlier-try", """
fn choose(p:u64,r:result)->result needs{native}{
    let dst=p; let n=try r; ok(packed_set(dst,n))
}
""", "match @choose(16,err(33)){ok(n){n} err(e){e}}", 16, b"")


def pairs():
    # Pair constraints preserve origin diagnostics. A skipped store cannot
    # supply an index for the fresh-descriptor check.
    for name, statement, out, mark, after in [
        ("fresh", "store", "packed_slice(13,6)", "@", b"!PQR"),
        ("same", "store", "s", "~", b"O!QR"),
        ("apart", "store", "packed_slice(17,2)", "", b"OPQR"),
        ("branch", "if flag {store};", "packed_slice(13,6)", "", b"OPQR"),
        ("loop", "for k in range(0) {store};", "packed_slice(13,6)", "", b"OPQR"),
    ]:
        body = statement.replace("store", "let n=value(slice_put(dst,index,33));")
        yield name, frames.PRELUDE + f"""
fn edit(src:slice,out:slice,i:u64,flag:bool)->unit needs{{native,stdout}}{{
    let dst=out; let index=wrap_add(i,1); borrow v=src;
    sample(v); {body} sample(v)
}}
fn main()->unit needs{{native,stdout}}{{
    for i in range(48) {{let init=packed_set(i,wrap_add(i,65));}};
    let s=packed_slice(14,4); {mark}edit(s,{out},0,false)
}}
""", b"OPQR" + after


def positions(compiler, host, tmp):
    # All formal positions feed a chain of aliases ending at local slot 63.
    # Every other parameter would produce the opposite verdict.
    for p, mark, byte in [(17, "@", 33), (18, "", 82)]:
        parts = [frames.PRELUDE]
        for i in range(16):
            args = ["16" if mark else "17"] * 16
            args[i] = str(p)
            params = ",".join(f"p{j}:u64" for j in range(16))
            copies = "".join(f"let a{j}=a{j-1};" for j in range(1, 48))
            parts.append(f"""
fn relay{i}({params})->u64 needs{{native}}{{
    let a0=p{i}; {copies} packed_set(a47,33)
}}
fn probe{i}()->unit needs{{native,stdout}}{{
    let init=packed_set(17,82); borrow v=packed_slice(17,1); sample(v);
    let n={mark}relay{i}({','.join(args)}); sample(v)
}}
""")
        calls = "".join(f"probe{i}();" for i in range(16))
        parts.append(f"fn main()->unit needs{{native,stdout}}{{{calls}}}")
        path = tmp / f"positions-{p}.oil"
        issues = checks.decisions(compiler, path, "".join(parts))
        checks.images(compiler, host, path, issues, output=bytes([82, byte]) * 16)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?", help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    runners, _ = checks.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, configure the other CPU's emulator for --both")
    native = next(host for host, runner in runners.items() if not runner)
    programs = list(pairs())
    for c in examples():
        trace = c.trace()
        changed = trace[:4] != trace[4:8]
        assert c.marked.count("@") == 1
        programs.append((c.name, c.marked if changed else c.marked.replace("@", ""), trace))
    assert len({name for name, _, _ in programs}) == len(programs)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                checks.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            for name, marked, trace in programs:
                path = tmp / f"{name}.oil"
                issues = checks.decisions(compiler, path, marked)
                checks.images(compiler, host, path, issues, output=trace)
            positions(compiler, host, tmp)
            print(f"{host} verified {len(programs)} examples and all 16 parameters at slot 63", flush=True)
            intervals(compiler, host, tmp)
            print(f"{host} verified 2318 changed loans and 3477 stable intervals", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    main()
