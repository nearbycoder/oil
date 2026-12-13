"""Exercise delayed stdout commits and their caller's live loans on Linux."""
import argparse
from collections import Counter
from importlib import import_module
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parent.parent
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
oracle = import_module("ownership-model.verify")
OVERLAP = "write overlaps borrowed slice"
UNKNOWN = "cannot prove write disjoint from borrowed slice"
HELPER = "cannot prove helper write disjoint from borrowed slice"
PRELUDE = """fn value(r:result)->u64{match r {ok(n){n} err(e){e}}}
"""
ONE = """fn one(p:u64)->unit needs{native,stdout}{
    let b=value(capture_begin(p,1)); write("#"); let n=value(capture_end());
}
"""


def model_cases():
    # Require a rejection at the actual closing operation or caller.
    for case in oracle.cases():
        if case.name.startswith(("three.capture", "dynamic.capture")):
            trace, _, changed, _, _ = case.run_model()
            marked = case.marked
            if changed:
                prefix, suffix = marked.rsplit("@", 1)
                marked = prefix.replace("@", "") + "@" + suffix
            yield case.name, marked, trace, case.stdin, OVERLAP if changed else ""
    for name, data, _, trace in oracle.REPRO_SPECS:
        if name in ("second-capture.oil", "dynamic-capture-loop.oil"):
            source = (oracle.REPRO_DIR / name).read_text()
            site = "cap2(2)" if name == "second-capture.oil" else "capture_end()"
            assert source.count(site) == 1
            yield name, source.replace(site, "@" + site), trace, data, OVERLAP


def probe(name, action, helpers="", *, pos=16, after=65, refusal="", number=2):
    # Initialize one observed byte independently from the transfer. The
    # opaque cell read can be masked, passed through a relay or left unknown.
    source = PRELUDE + f"""fn main()->unit needs{{native,stdout}}{{
    let a=packed_set({pos},65); let seed=put_cell(90,{number});
    borrow v=packed_slice({pos},1);
    print(value(slice_get(v,0)));
    {action}
    print(value(slice_get(v,0)))
}}
{helpers}"""
    verdict = refusal or (OVERLAP if after != 65 else "")
    assert source.count("@") == int(bool(verdict)), name
    return name, source, f"65\n{after}\n".encode(), b"", verdict


def additional():
    # Reordered bounds, a decoy write and three owned commits. Test a
    # second invocation after an earlier helper already closed a capture.
    mixed = ONE + """fn relay(c:u64,p:u64)->unit needs{native,stdout}{many(p,c)}
fn many(p:u64,c:u64)->unit needs{native,stdout}{
    one(0); let z=packed_set(72,7); one(4);
    let b=value(capture_begin(wrap_add(p,1),c));
    write("!"); let n=value(capture_end());
}
"""
    yield probe("mixed", "one(5); @relay(2,1);", mixed, after=33)
    yield probe("mixed-spare", "one(5); relay(2,1);", mixed, pos=24)
    yield probe("mixed-overflow", "relay(0,1);", mixed)
    yield probe("mixed-store", "@relay(2,2);", mixed, pos=72, after=7)
    # A busy begin cannot steal the first end from the caller. Subsequent
    # captures in the same callee do obtain their own destinations.
    double = ONE + "fn twice(p:u64)->unit needs{native,stdout}{one(2);one(p)}"
    start = "let b=value(capture_begin(0,1));"
    yield probe("busy-first", start + "twice(4);", double)
    yield probe("busy-second", start + "@twice(2);", double, after=35)
    yield probe("busy-overflow", start + 'write("!"); @twice(2);', double, after=35)
    yield probe("open-suffix", 'open(2);write("!");let n=value(@capture_end());',
                ONE + """fn open(p:u64)->unit needs{native,stdout}{
    one(0); let b=value(capture_begin(p,1));
}
""", after=33)
    yield probe("deferred", "let n=value(@run(defer(edit,2),0));", ONE + """
fn edit(p:u64,s:u64)->result needs{native,stdout}{one(s);one(p);ok(0)}
""", after=35)

    linear = """fn relay(n:u64,d:u64)->unit needs{native,stdout}{emit(d,n)}
fn emit(p:u64,k:u64)->unit needs{native,stdout}{
    let b=value(capture_begin(p,6)); write("+");
    for i in range(k){write("!#");}; let c=value(capture_end());
}
"""
    yield probe("dynamic-linear", "@relay(cell(90)&3,1);", linear, pos=39, after=0)
    yield probe("known-linear", "relay(1,1);", linear, pos=32)
    yield probe("known-overflow", "relay(3,1);", linear)
    yield probe("dynamic-adjacent", "relay(cell(90)&3,1);", linear, pos=48)
    yield probe("dynamic-empty", "relay(0,1);", linear)
    yield probe("dynamic-unknown", "@relay(cell(90),1);", linear, after=33, refusal=HELPER)
    yield probe("dynamic-unknown-clear", "relay(cell(90),3);", linear)
    yield probe("dynamic-address", "@one(cell(90)&3);", ONE, after=35)
    yield probe("dynamic-high", "one(wrap_add(3,cell(90)&1));", ONE)
    yield probe("dynamic-low", "one(cell(90)&1);", ONE)
    yield probe("unknown-address", "@one(cell(90));", ONE, after=35, refusal=HELPER)
    yield probe("unknown-direct", 'let b=value(capture_begin(cell(90),1));'
                'write("#");let n=value(@capture_end());', after=35, refusal=UNKNOWN)
    yield probe("unknown-length", 'let b=value(capture_begin(2,1));'
                'write(cell(90));let n=value(@capture_end());', after=50, refusal=UNKNOWN)
    yield probe("unknown-empty", 'let b=value(capture_begin(cell(90),1));let n=value(capture_end());')
    yield probe("unknown-overflow", 'let b=value(capture_begin(cell(90),1));'
                'write("!!");let n=value(capture_end());')
    yield probe("branch-shorter", 'let b=value(capture_begin(2,1));'
                'if cell(90)==1 {write("!!")} else {write("!")};let n=value(@capture_end());', after=33, refusal=UNKNOWN)
    yield probe("branch-suffix", 'let b=value(capture_begin(2,2));'
                'if cell(90)==1 {write("!!")};write("!");let n=value(@capture_end());', after=33, refusal=UNKNOWN)
    yield probe("unknown-loan", 'borrow w=packed_slice(cell(90),1);'
                'let b=value(capture_begin(2,1));write("#");let n=value(@capture_end());',
                pos=32, number=16, refusal=UNKNOWN)

    close = """fn maybe(n:u64)->unit needs{native,stdout}{
    if n==2 {let c=value(capture_end());}
}
"""
    yield probe("conditional-close", 'let b=value(capture_begin(2,1));write("!");@maybe(cell(90));',
                close, after=33, refusal=HELPER)
    yield probe("conditional-clear", 'let b=value(capture_begin(3,1));write("!");maybe(cell(90));', close)
    yield probe("conditional-helper", 'if cell(90)==2 {@one(2)};', ONE, after=35, refusal=HELPER)
    yield probe("conditional-helper-clear", 'if cell(90)==2 {one(3)};', ONE)
    yield probe("both-overflow", 'let b=value(capture_begin(2,1));if cell(90)==2 {write("!!")} '
                'else {write("!!!")};let c=value(capture_end());')

    append = 'fn append(n:u64)->unit needs{stdout}{for i in range(n){write("!")};}'
    call = 'let b=value(capture_begin(1,4));append(cell(90)&3);'
    yield probe("append-loop", call + 'let n=value(@capture_end());', append, after=33)
    yield probe("append-spare", call + 'let n=value(capture_end());', append, pos=32)
    # Borrowed parameters are live at invocation even without an outer
    # lexical loan. The second call writes the first byte of that view.
    for p in (2, 3):
        hit = p == 2
        marked = PRELUDE + ONE + f"""
fn sample(borrow v:slice,p:u64)->unit needs{{native,stdout}}{{
    print(value(slice_get(v,0))); one(0);one(p);print(value(slice_get(v,0)))
}}
fn main()->unit needs{{native,stdout}}{{
    let a=packed_set(16,65); {"@" if hit else ""}sample(packed_slice(16,1),{p})
}}
"""
        yield f"parameter-{p}", marked, b"65\n35\n" if hit else b"65\n65\n", b"", OVERLAP if hit else ""

    # Check the last available triple and the first one beyond the pool.
    # A checked call cannot silently forget the truncated final commit.
    for n in (199, 200):
        many = ONE + "fn batch(p:u64)->unit needs{native,stdout}{" + "one(0);" * (n-1) + "one(p)}"
        yield probe(f"pool-{n}", "@batch(2);", many, after=35, refusal=HELPER if n == 200 else "")
        if n == 199:
            yield probe("pool-clear", "batch(3);", many)


def verify(compiler, host, tmp, name, marked, trace, data, verdict):
    source = tmp / (name.replace(".", "-") + ".oil")
    raw, sites = oracle.strip_markers(marked)
    source.write_bytes(raw)
    for mode, flags in (("ordinary", ()), ("strict", ("--strict-borrows",)), ("checked", ("--checked",))):
        issue = oracle.check_oil(compiler, [source], flags)
        assert issue == oracle.check_oil(compiler, [source], ("--must-use", *flags))
        reject = (mode == "strict" and verdict == OVERLAP) or (mode == "checked" and verdict)
        expected = (str(source), verdict, sites[0], sites[0]) if reject else None
        assert issue == expected, (host, name, mode, issue, expected)
        pair = oracle.build_and_run(compiler, host, [source], source, mode, flags, issue, trace, data)
        if mode == "ordinary":
            ordinary = pair
        elif not reject:
            assert pair == ordinary, (host, name, mode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?", help="directory containing staged oil-linux-* compilers")
    parser.add_argument("--both", action="store_true", help="require native and emulated Linux")
    args = parser.parse_args()
    runners, _ = oracle.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 for --both")
    native = next(host for host, runner in runners.items() if not runner)
    cases = [*model_cases(), *additional()]
    assert len({name for name, *_ in cases}) == len(cases)
    counts = Counter(verdict for *_, verdict in cases)
    for host, runner in runners.items():
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                oracle.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            for case in cases:
                verify([*runner, stage], host, tmp, *case)
        print(f"{host} {len(cases)} ordinary executions, {counts[OVERLAP]} strict conflicts, "
              f"{counts[UNKNOWN] + counts[HELPER]} additional checked refusals, {counts['']} controls", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    main()
