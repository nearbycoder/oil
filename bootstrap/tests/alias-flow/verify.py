"""Exercise forwarded destination expressions in the Linux borrow checker."""
import argparse
from collections import Counter
from importlib import import_module
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
model = import_module("ownership-model.verify")
OVERLAP = "write overlaps borrowed slice"
UNKNOWN = "cannot prove helper write disjoint from borrowed slice"


def witnesses():
    for case in model.cases():
        if case.name.startswith(("alias.", "gen.alias-")):
            out = case.run_model()[0]
            code, sites = model.strip_markers(case.marked)
            yield case.name, code, sites, out, OVERLAP if case.expected_mutation else None
    for name in ("forwarded-branch-addr", "forwarded-subslice"):
        src = (TESTS / "ownership-model/repros" / f"{name}.oil").read_bytes()
        yield name, src, [src.rindex(b"relay(")], b"65\n35\n", OVERLAP


def probe(name, helpers, action, change, *, unknown=False, setup=""):
    source = helpers + """
fn sample(borrow s:slice)->unit needs{native,stdout}{
    match slice_get(s,0) {ok(n){print(n)} err(e){process_exit(1)}}
}
fn main()->unit needs{args,native,stdout}{
    let start=packed_set(37,65);
    """ + setup + """
    borrow view=packed_slice(37,1);
    sample(view);
    """ + action + """
    sample(view)
}
"""
    code, sites = model.strip_markers(source)
    assert len(sites) == 1
    out = b"65\n90\n" if change else b"65\n65\n"
    return name, code, sites, out, UNKNOWN if unknown else OVERLAP if change else None


def controls():
    # The unselected value has the opposite verdict. The relay permutes
    # parameters, and the writer reads a local copy of the condition.
    choose = """
fn route(a:u64,b:u64,c:bool)->u64 needs{native}{choose(c,b,a)}
fn choose(flag:bool,left:u64,right:u64)->u64 needs{native}{
    let condition=flag;
    let dst=if condition {left} else {right};
    packed_set(dst,90)
}
"""
    for flag, change in (("false", True), ("true", False)):
        yield probe("pick-" + flag, choose, f"let n=@route(37,39,{flag});", change)
    yield probe("unknown-flag", choose, "let n=@route(39,37,argc()==0);", True, unknown=True)
    yield probe("equal-inputs", choose, "let n=@route(39,39,argc()==0);", False)

    # Test each destination unit independently. In the word and cell
    # stores the changed byte is in the middle of the eight-byte write.
    for label, target, other, action in (
        ("word", 33, 38, f"packed_put_word(dst,{90 << 32})"),
        ("cell", 4, 5, f"put_cell(dst,{90 << 40})"),
        ("index", 3, 4, "slice_put(packed_slice(34,6),dst,90)"),
    ):
        helpers = f"""fn route(flag:bool,x:u64,y:u64)->unit needs{{native}}{{
    let dst=if flag {{x}} else {{y}};
    let _discard_write={action};
}}"""
        for flag, changed in (("true", True), ("false", False)):
            yield probe(f"{label}-{flag}", helpers, f"@route({flag},{target},{other});", changed)

    # Copy each logical field before a later constructor reuses its frame.
    fields = """
record Dest<T>(spare:u64,item:T);
fn route(a:Dest<u64>,b:Dest<u64>)->u64 needs{native}{
    let dest=a;
    packed_set(dest.item,90)
}
"""
    for a, b in ((37, 11), (11, 37)):
        yield probe(f"field-{a}", fields,
                    f"let n=@route(Dest(item:{a},spare:{b}),Dest({a},{b}));", a == 37)
    slices = """
record Views<T>(a:T,b:T);
fn route(pair:Views<slice>)->result needs{native}{
    let part=subslice(pair.b,2,3);
    slice_put(part,1,90)
}
"""
    for a, b in ((34, 32), (32, 34)):
        yield probe(f"slice-field-{b}", slices,
                    f"let _discard_r=@route(Views(packed_slice({a},6),packed_slice({b},6)));", b == 34)

    variants = """
enum Task { Ignore(u64), First(u64), Last(u64) }
fn route(d:Task)->u64 needs{native}{apply(d)}
fn apply(d:Task)->u64 needs{native}{
    match d {
        Task.First(p){packed_set(p,90)}
        Task.Ignore(p){p}
        Task.Last(p){packed_set(p,90)}
    }
}
"""
    for tag in ("Last", "Ignore"):
        yield probe("arm-" + tag, variants, f"let n=@route(Task.{tag}(37));", tag == "Last")

    # Retain the original seven-byte extent even after shrinking to one.
    views = """
fn part(s:slice)->slice{subslice(subslice(s,1,6),2,1)}
fn route(x:slice,y:slice,flag:bool)->slice{
    let parent=if flag {x} else {y};
    part(parent)
}
fn write_to(s:slice)->result needs{native}{slice_put(s,0,90)}
"""
    for size in (7, 6):
        yield probe(f"returned-{size}", views,
                    f"let r=route(packed_slice(0,8),packed_slice(34,{size}),false);"
                    "let _discard_n=@write_to(r);", size == 7)

    for count, start in ((3, 31), (0, 31), (0, 37)):
        body = f"""fn route(x:u64)->u64 needs{{native}}{{
    let dest=fold i in range({count}) with pos=x {{wrap_add(pos,2)}};
    packed_set(dest,90)
}}"""
        yield probe(f"fold-{count}-{start}", body, f"let n=@route({start});", start + 2 * count == 37)
    shadow = """
fn keep(p:u64,n:u64)->u64{p}
fn route(wrap_add:fn(u64,u64)->u64,x:u64)->u64 needs{native}{
    let dest=fold i in range(3) with pos=x {wrap_add(pos,2)};
    packed_set(dest,90)
}
"""
    yield probe("callback", shadow, "let n=@route(keep,37);", True, unknown=True)
    wrapped = """
fn route(x:u64)->u64 needs{native}{
    let dest=fold i in range(2) with pos=x {wrap_add(pos,19)};
    packed_set(dest,90)
}
"""
    yield probe("wrapped", wrapped, "let n=@route(18446744073709551615);", True, unknown=True)

    delayed = """
fn edit(base:u64,byte:u64)->result needs{native}{
    let dst=subslice(packed_slice(base,5),2,3);
    slice_put(dst,1,byte)
}
"""
    for base in (34, 35):
        yield probe(f"deferred-{base}", delayed, "let _discard_r=@run(plan,90);",
                    base == 34, setup=f"let plan=defer(edit,{base});")

    # Publishing more independent choices than the expression arena
    # can retain must degrade to a checked refusal, never a stale proof.
    full = "".join(
        f"fn pick{i}(b:bool,x:u64,y:u64)->u64 needs{{native}}"
        "{let dst=if b{x}else{y};packed_set(dst,90)}\n" for i in range(160)
    )
    yield probe("capacity", full, "let n=@pick159(true,37,20);", True, unknown=True)


def verify(compiler, host, tmp, case):
    name, code, sites, out, expected = case
    path = tmp / f"{name}.oil"
    path.write_bytes(code)
    plain = model.build_and_run(compiler, host, [path], path, "plain", (), None, out)
    for flag in ("--strict-borrows", "--checked"):
        issue = model.check_oil(compiler, [path], (flag,))
        assert model.check_oil(compiler, [path], ("--must-use", flag)) == issue, name
        message = None if flag == "--strict-borrows" and expected == UNKNOWN else expected
        if message:
            assert issue and issue[0] == str(path) and issue[1] == message and issue[2] in sites, (
                name, message, sites, issue)
        else:
            assert issue is None, (name, issue)
        pair = model.build_and_run(compiler, host, [path], path, flag[2:], (flag,), issue, out)
        if not issue:
            assert plain == pair, (name, flag, "image or map changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    runners, _ = model.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, configure the other CPU's emulator for --both")
    native = next(host for host, runner in runners.items() if not runner)
    suite = list(witnesses())
    assert len(suite) == 28
    suite.extend(controls())
    assert len({case[0] for case in suite}) == len(suite)
    counts = Counter(case[-1] for case in suite)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                model.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            for case in suite:
                verify([*runner, stage], host, tmp, case)
            print(f"{host} verified {counts[OVERLAP]} overlaps, {counts[None]} stable controls, "
                  f"{counts[UNKNOWN]} checked refusals", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    main()
