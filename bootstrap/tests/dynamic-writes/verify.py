"""Exercise non-capture transfer checks on the Linux compiler hosts."""
import argparse
from collections import Counter
from importlib import import_module
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
oracle = import_module("ownership-model.verify")
OVERLAP = "write overlaps borrowed slice"
DIRECT = "cannot prove write disjoint from borrowed slice"
HELPER = "cannot prove helper write disjoint from borrowed slice"


def witnesses():
    for case in oracle.cases():
        if not case.name.startswith(("dynamic.", "gen.dyn-")) or "capture" in case.name:
            continue
        output, _, mutated, _, _ = case.run_model()
        # The last marker is the outer call after argument substitution.
        sites = case.marked.count("@")
        assert mutated == bool(sites)
        message = (HELPER if sites > 1 else DIRECT) if mutated else ""
        yield case.name, case.marked, case.stdin, output, message

    repro = (oracle.REPRO_DIR / "dynamic-copy-length.oil").read_text()
    yield "repro", repro.replace("= copy_dyn(", "= @copy_dyn("), b"\x03", b"65\n90\n", HELPER


def boundaries():
    # The first input byte determines n. Moves from byte 32 and reads of
    # the following input both replace byte 14 with Z when n >= 3.
    def sample(name, call, message="", after=65, *, helpers="", n=4, at=14, start="", setup=""):
        marked = f"""fn value(r:result)->u64 {{match r {{ok(x){{x}} err(e){{e}}}}}}
{helpers}
fn main()->unit needs{{native,stdin,stdout}}{{
    let a=packed_set(12,1);
    let b=packed_set({at},65);
    let c=packed_set(15,90);
    let d=packed_set(34,90);
    let e=packed_set(65,1);
    let got=value(packed_read(60,1));
    let n=packed_get(60) & 7;{setup}
    borrow v=packed_slice({start or at},1);
    print(value(slice_get(v,0)));
    let result={call};
    print(value(slice_get(v,0)))
}}
"""
        assert marked.count("@") == 1
        return name, marked, bytes([n]) + b"ABZDEFG", f"65\n{after}\n".encode(), message

    # Compare the union of possible writes with the intersection that
    # is covered even at the minimum length. Keep a half-open endpoint.
    yield sample("masked-low", "@packed_copy(12,32,n & 1)")
    yield sample("minimum-hit", "@packed_copy(12,32,wrap_add(3,n & 1))", OVERLAP, 90)
    yield sample("minimum-touch", "@packed_copy(12,32,wrap_add(2,n & 1))", DIRECT)
    yield sample("branch-hit", "@packed_copy(12,32,if n==4 {3} else {5})", OVERLAP, 90)
    yield sample("source-only", "@packed_copy(20,14,n)")
    yield sample("unbounded-high", "@packed_copy(15,32,cell(120))")
    yield sample("zero", "@packed_copy(cell(120),32,0)")
    yield sample("opaque-zero", "@packed_copy(12,32,0)", start="wrap_add(10,n)")
    yield sample("opaque-nonempty", "@packed_copy(12,32,3)", DIRECT, 90, start="wrap_add(10,n)")
    yield sample("last-source-byte", "@packed_copy(12,33554431,n)", n=1)
    yield sample("read-too-long", "value(@packed_read(12,18446744073709551615))")
    yield sample("empty-text", 'value(@bytes_to_cells("",n,2))')
    yield sample("short-capacity", 'value(@bytes_to_cells("ab",n,1))', n=1)
    yield sample("actual-length", 'value(@bytes_to_cells("A",0,n))')
    yield sample("unknown-capacity", 'value(@bytes_to_cells("A",1,n))', DIRECT, 0)

    # Reverse declaration order and argument order. Interleave a fixed
    # store, a dynamic read and a copy to exercise the shared transcript.
    mixed = """fn relay(n:u64,d:u64)->u64 needs{native,stdin}{edit(d,n)}
fn edit(p:u64,n:u64)->u64 needs{native,stdin}{
    let first=packed_set(0,12);
    let second=value(packed_read(wrap_add(p,2),n));
    packed_copy(21,32,n)
}"""
    yield sample("mixed-hit", "@relay(n,10)", HELPER, 90, helpers=mixed)
    yield sample("mixed-definite", "@relay(4,10)", OVERLAP, 90, helpers=mixed)
    yield sample("mixed-low", "@relay(n & 1,10)", helpers=mixed)
    yield sample("mixed-high", "@relay(n,wrap_add(13,n))", helpers=mixed)

    guard = """fn guarded(n:u64)->u64 needs{native}{
    if n<=2 {packed_copy(12,32,n)} else {0}
}"""
    yield sample("helper-guard", "@guarded(n)", helpers=guard, n=2)
    yield sample("helper-guard-hit", "@guarded(n)", HELPER, 90, helpers=guard.replace("<=2", "<=3"), n=3)
    yield sample("added-guard", "if k<=2 {@packed_copy(12,32,k)} else {0}", n=2,
                 setup=" let k=wrap_add(0,n);")
    remove = "fn compact(k:u64,p:u64)->u64 needs{native}{packed_remove(p,k,64)}"
    yield sample("compact-hit", "@compact(4,12)", OVERLAP, 90, helpers=remove)
    yield sample("compact-low", "@compact(n & 1,12)", helpers=remove)
    cells = """fn outer(c:u64,x:bytes)->result needs{native}{inner(x,c)}
fn inner(s:bytes,d:u64)->result needs{native}{bytes_to_cells(s,d,4)}"""
    yield sample("cells-utf8", 'value(@outer(0,"λ"))', OVERLAP, 0, helpers=cells)
    yield sample("cells-short", 'value(@outer(0,"X"))', helpers=cells)
    yield sample("cells-dynamic", 'value(@outer(n,"Z"))', HELPER, 90, helpers=cells, n=2, at=16)

    handler = "fn transfer(d:u64,len:u64)->result needs{native}{ok(packed_copy(d,32,len))}"
    yield sample("service-low", "value(@run(defer(transfer,12),n & 1))", helpers=handler)
    yield sample("service-hit", "value(@run(defer(transfer,12),n))", HELPER, 90, helpers=handler)
    yield sample("input-high", "value(@run(defer(transfer,wrap_add(15,n)),4))", helpers=handler)

    # A forwarded borrowed parameter is resolved at the outer call.
    # Passing an opaque descriptor to the same function must still fail.
    forward = """fn relay(borrow s:slice,p:u64)->u64 needs{native}{edit(p,s)}
fn edit(d:u64,borrow v:slice)->u64 needs{native}{packed_copy(d,32,3)}"""
    yield sample("forwarded-hit", "@relay(v,12)", OVERLAP, 90, helpers=forward)
    yield sample("forwarded-clear", "@relay(v,11)", helpers=forward)
    yield sample("opaque", "@relay(packed_slice(n,1),3)", HELPER, helpers=forward)
    yield sample("opaque-forwarded", "@relay(v,12)", HELPER, 90, helpers=forward, start="wrap_add(10,n)")

    # Remove the lexical loan. Only the parameter of relay protects byte 14.
    for dest, message, after in ((11, "", 65), (12, OVERLAP, 90)):
        marked = forward + f"""
fn main()->unit needs{{native,stdout}}{{
    let before=packed_set(14,65);
    let source=packed_set(34,90);
    print(packed_get(14));
    let count=@relay(packed_slice(14,1),{dest});
    print(packed_get(14))
}}
"""
        yield f"parameter-{dest}", marked, b"", f"65\n{after}\n".encode(), message


def verify(compiler, host, tmp, name, marked, stdin, expected, message):
    data, sites = oracle.strip_markers(marked)
    path = tmp / (name + ".oil")
    path.write_bytes(data)
    for mode, flags in (("plain", ()), ("strict", ("--strict-borrows",)), ("checked", ("--checked",))):
        diagnostic = message if mode == "checked" or (mode == "strict" and message == OVERLAP) else ""
        want = (str(path), diagnostic, sites[-1], sites[-1]) if diagnostic else None
        for extra in ((), ("--must-use",)):
            actual = oracle.check_oil(compiler, [path], flags + extra)
            assert actual == want, (name, mode, actual, want)
        image = oracle.build_and_run(compiler, host, [path], path, mode, flags, want, expected, stdin)
        if mode == "plain":
            ordinary = image
        elif not diagnostic:
            assert image == ordinary, (name, mode, "image or source map differs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?", help="staged Linux compiler directory")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    runners, _ = oracle.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 for --both")
    native = next(host for host, runner in runners.items() if not runner)
    programs = list(witnesses())
    assert len(programs) == 20
    programs.extend(boundaries())
    assert len({p[0] for p in programs}) == len(programs)
    counts = Counter(p[-1] for p in programs)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                oracle.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            for program in programs:
                verify([*runner, stage], host, tmp, *program)
            print(f"{host} {len(programs)} ordinary traces, {counts[OVERLAP]} definite conflicts, "
                  f"{counts[DIRECT] + counts[HELPER]} checked refusals, {counts['']} controls", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    main()
