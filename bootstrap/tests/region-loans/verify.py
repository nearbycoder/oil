"""Check region writes against live raw loans on the Linux native compilers."""
import argparse
from collections import Counter
from importlib import import_module
import json
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
model = import_module("ownership-model.verify")
REGIONS = model.REGIONS
HIT = "write overlaps borrowed slice"
UNKNOWN = "cannot prove region write disjoint from borrowed slice"
OPAQUE = "cannot prove helper write disjoint from borrowed slice"

PRELUDE = """fn take(r:result)->u64 needs{native}{
    match r { err(code){fault("bad status",code)} ok(x){let alias=x; alias} }
}
fn inspect(r:result)->u64 { match r {ok(x){x} err(e){e}} }
fn allocate(size:u64,base:u64)->result needs{native}{region_open(base,size)}
fn send(k:u64)->result needs{native}{let fresh=try region_transfer(k); ok(fresh)}
"""
OPEN = """let owner=take(allocate(12,66));
    let init=take(region_put(owner,4,65));"""


def cases(tmp):
    # Include every independently modelled region trace and the small repro.
    for case in model.cases():
        if case.use_regions:
            expected, _, changed, *_ = case.run_model()
            yield case.name, case.marked, expected, HIT if changed else "", case.stdin, [REGIONS]
    repro = (model.REPRO_DIR / "region-reset-helper.oil").read_text()
    yield "repro", repro.replace("wipe(owner)", "@wipe(owner)"), b"65\n0\n", HIT, b"", [REGIONS]

    def probe(name, action, after=65, *, setup=OPEN, helpers="", refusal="", loan="packed_slice(70,1)",
              stdin=b"", sources=None):
        code = f"""{PRELUDE}{helpers}
fn main()->unit needs{{native,stdout,stdin}}{{
    {setup}
    borrow view={loan};
    print(take(slice_get(view,0)));
    let observed=inspect({action});
    print(take(slice_get(view,0)))
}}
"""
        return (name, code, f"65\n{after}\n".encode(), refusal or (HIT if after != 65 else ""), stdin,
                [REGIONS] if sources is None else sources)

    for at in (0, 1, 4, 5, 9):
        yield probe(f"word-{at}", f"@region_put32_le(owner,{at},589505315)", 35 if 1 <= at <= 4 else 65)
    yield probe("invalid-byte", "@region_put(owner,4,256)")
    yield probe("invalid-word", "@region_put32_le(owner,4,4294967296)")
    yield probe("empty-copy", "@region_copy(owner,4,owner,0,0)")
    yield probe("short-source", "@region_copy(owner,4,owner,12,1)")
    yield probe("read", "@region_read(owner,4,1)", 35, stdin=b"#")
    yield probe("adjacent-read", "@region_read(owner,3,1)", stdin=b"#")
    yield probe("readonly", "@region_get(owner,4)")
    yield probe("finish", "@region_finish(owner,ok(0))")
    yield probe("borrowed-key", "@region_put(part,2,35)", 35,
                setup=OPEN + "let part=take(region_borrow(owner,2,6));")
    yield probe("short-loan", "@region_put(part,2,35)",
                setup=OPEN + "let part=take(region_borrow(owner,2,2));")
    yield probe("empty-loan", "@region_put(part,0,35)",
                setup=OPEN + "let part=take(region_borrow(owner,4,0));")
    yield probe("loan-has-no-reset", "@region_reset(part)",
                setup=OPEN + "let part=take(region_borrow(owner,2,6));")
    for size in (4, 5):
        yield probe(f"opening-{size}", f"@allocate({size},66)", 0 if size == 5 else 65,
                    setup="let init=packed_set(70,65);")
    both = OPEN + "let other=take(region_open(90,12)); let other_init=take(region_put(other,0,37));"
    yield probe("source-only", "@region_copy(other,0,owner,4,1)", setup=both)
    yield probe("copy", "@region_copy(owner,4,other,0,1)", 37, setup=both)
    yield probe("finish-result", "@region_reset(next)", 0,
                setup=both + "let next=take(region_finish(other,send(owner)));")
    relay = """fn pass(other:u64,k:u64)->result needs{native}{
    let x=other;
    let y=k;
    deeper(y,x)
}
fn deeper(k:u64,unused:u64)->result needs{native}{
    let raw=packed_set(12,33);
    let moved=try send(k);
    region_reset(moved)
}"""
    yield probe("relay", "@pass(other,owner)", 0, setup=both, helpers=relay)
    yield probe("relay-clear", "@pass(owner,other)", setup=both, helpers=relay)
    yield probe("direct-match", "@region_reset(reissued)", 0,
                setup=OPEN + "let reissued=match send(owner){ok(k){k} err(e){fault(\"exit\",e)}};")
    yield probe("key-result-copy", "@region_put(again,4,35)", 35,
                setup=OPEN + "let next=send(owner);let copy=next;let again=take(copy);")
    # No lexical loan in the caller. Both actuals become live at invocation.
    for start, trace, verdict in ((70, b"65\n0\n", HIT), (78, b"0\n0\n", "")):
        yield (f"parameter-{start}", PRELUDE + f"""
fn touch(k:u64,borrow v:slice)->unit needs{{native,stdout}}{{
    print(take(slice_get(v,0))); let fresh=take(region_reset(k)); print(take(slice_get(v,0)))
}}
fn main()->unit needs{{native,stdout}}{{{OPEN} @touch(owner,packed_slice({start},1))}}
""", trace, verdict, b"", [REGIONS])
    yield probe("deferred", "@run(job,4)", 35, setup=OPEN + "let job=defer(change,owner);",
                helpers="fn change(k:u64,i:u64)->result needs{native}{region_put(k,i,35)}")
    yield probe("opaque-key", "@region_reset(cell(900))", 0, setup=OPEN + "let saved=put_cell(900,owner);",
                refusal=UNKNOWN)
    yield probe("opaque-base", "@region_reset(owner)", 0,
                setup="let saved=put_cell(900,66);" + OPEN.replace("12,66", "12,cell(900)"), refusal=UNKNOWN)
    yield probe("opaque-length", "@region_reset(owner)", 0,
                setup="let saved=put_cell(900,12);" + OPEN.replace("12,66", "cell(900),66"), refusal=UNKNOWN)
    yield probe("opaque-loan", "@region_reset(owner)", 0, setup=OPEN + "let saved=put_cell(900,70);",
                loan="packed_slice(cell(900),1)", refusal=UNKNOWN)
    yield probe("opaque-offset", "@region_put(owner,cell(900),35)", 35,
                setup=OPEN + "let saved=put_cell(900,4);", refusal=UNKNOWN)
    yield probe("offset-inside-disjoint", "@region_put(other,cell(900),35)", setup=both)
    yield probe("scalar-fallback", "@region_reset(inspect(send(owner)))", 0, refusal=UNKNOWN)
    yield probe("computed-key", "@region_reset(wrap_add(0,owner))", 0, refusal=UNKNOWN)
    yield probe("unknown-through-helper", "@touch(owner)", 35,
                setup=OPEN + "let saved=put_cell(900,4);", refusal=UNKNOWN,
                helpers="fn touch(k:u64)->result needs{native}{region_put(k,cell(900),35)}")
    yield probe("deep-call", "relay(" * 36 + "@region_reset(owner)" + ")" * 36, 0, refusal=UNKNOWN,
                helpers="fn relay(r:result)->result{r}")
    yield probe("capacity", "@many(owner)", 35, refusal=OPAQUE, helpers="""
fn step(k:u64)->unit needs{native}{let _discard_result=region_put(k,0,33);}
fn many(k:u64)->result needs{native}{""" + "step(k);" * 270 + "region_put(k,4,35)}")
    # Compile the projection before the library. Comments and spacing may
    # change. A modified implementation with identical names must fall back.
    renamed = tmp / "lib-copy.oil"
    renamed.write_text("// copy\n" + REGIONS.read_text().replace("fn ", "fn    "))
    projection = tmp / "extract.oil"
    projection.write_text("fn first(r:result)->u64 needs{native}{match r{ok(k){k} err(e){fault(\"bad\",e)}}}")
    yield probe("copied", "@region_reset(k)", 0, setup=OPEN + "let k=first(send(owner));",
                sources=[projection, renamed])
    changed = tmp / "modified.oil"
    changed.write_text(REGIONS.read_text().replace("_region_replace(owner, false)", "_region_replace(owner, true)"))
    yield probe("changed-transfer", "@region_transfer(owner)", 0, refusal=OPAQUE, sources=[changed])
    yield ("same-name", """fn region_reset(k:u64)->result needs{native}{ok(k)}
fn main()->unit needs{native}{borrow v=packed_slice(0,1);let _discard_x=@region_reset(0);}
""", b"", "", b"", [])


def verify(compiler, host, tmp, case):
    name, marked, expected, verdict, stdin, library = case
    raw, sites = model.strip_markers(marked)
    source = tmp / (name + ".oil")
    source.write_bytes(raw)
    sources = [*library, source]
    for mode, flags in (("ordinary", ()), ("strict", ("--strict-borrows",)), ("checked", ("--checked",))):
        message = verdict if mode == "checked" or (mode == "strict" and verdict == HIT) else ""
        issue = model.check_oil(compiler, sources, ("--all", *flags))
        assert model.check_oil(compiler, sources, ("--must-use", *flags)) == issue, (name, mode, issue)
        if message:
            assert issue is not None and issue[0] == str(source) and issue[1] == message, (name, mode, issue)
            assert issue[2] in sites and issue[3] == issue[2] + sum(p.stat().st_size + 1 for p in library), issue
        else:
            assert issue is None, (name, mode, issue)
        image = model.build_and_run(compiler, host, sources, source, mode, flags, issue, expected, stdin)
        if mode == "ordinary":
            plain = image
        elif not message:
            assert image == plain, (name, mode, "changed executable or map")


def recovery(compiler, tmp):
    app = tmp / "recovery.oil"
    code = PRELUDE + """
fn bad(k:u64)->bool needs{native}{region_reset(k)}
fn ok_after_error()->unit needs{native}{
    let x=take(region_open(0,5)); borrow b=packed_slice(6,2); let n=take(region_reset(x));
}
fn raw()->unit needs{native}{
    let k=take(region_open(1,6)); borrow b=packed_slice(6,2); let n=take(region_reset(k));
}
fn main()->unit needs{native}{borrow b=packed_slice(0,1); let n=take(region_reset(cell(1)));}
"""
    app.write_text(code)
    proc = model.run(*compiler, "check", "--checked", "--json", "--all", REGIONS, app)
    assert proc.returncode == 2 and not proc.stderr, proc
    rows = json.loads(proc.stdout)["diagnostics"]
    assert [(r["message"], r["byte"]) for r in rows] == [
        ("return type mismatch", code.index("bad(")), (HIT, code.rindex("region_reset(k)")),
        (UNKNOWN, code.index("region_reset(cell"))], rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged native compilers")
    parser.add_argument("--both", action="store_true", help="require native and emulated Linux")
    args = parser.parse_args()
    runners, _ = model.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 for --both")
    native = next(host for host, runner in runners.items() if not runner)
    with tempfile.TemporaryDirectory() as directory:
        for host, runner in runners.items():
            tmp = Path(directory) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / ("oil-" + host)
            if args.compilers is None:
                model.build([BOOT / "seeds" / ("oil-" + native)], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            counts = Counter()
            for case in cases(tmp):
                verify(compiler, host, tmp, case)
                counts[case[3]] += 1
            recovery(compiler, tmp)
            print(f"{host} {sum(counts.values())} ordinary traces, {counts[HIT]} exact conflicts, "
                  f"{counts[UNKNOWN] + counts[OPAQUE]} checked refusals, {counts['']} controls and recovery",
                  flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    main()
