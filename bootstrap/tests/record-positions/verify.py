"""Check positions projected from immutable records on Linux."""
import argparse
from importlib import import_module
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
checks = import_module("helper-loans.verify")
probes = import_module("ownership-probes.programs")
DECLS = """record Row(pos:u64, other:u64);
record Mixed<A,B>(tag:option<bool>, pos:A, data:B, other:A);
enum Choice { A(u64), B(u64), C(u64) }
fn opaque(r:Row)->Row{r}
""" + probes.POKE.replace("@", "")


def cases():
    # Keep the original witness and control byte for byte.
    for case in probes.cases():
        if case.name in ("payload.record-15", "payload.record-18"):
            yield case

    def probe(name, dest, setup, pos="r.pos", view="buf"):
        return probes.Case(name, dest, b"!", setup + "\n" + probes.loan(f"let n = @poke({pos});", view), DECLS)

    for dest, other in ((15, 18), (18, 15)):
        # Keep the decoy on the opposite side of the loan boundary.
        base = f"let base=Row({other},{dest});"
        row = f"Row(pos:{dest},other:{other})"
        yield probe(f"temporary-{dest}", dest, "", f"{row}.pos")
        yield probe(f"nested-{dest}", dest, f"let r=Row(pos:{row}.pos,other:Row({other},{dest}).pos);")
        yield probe(f"reversed-{dest}", dest, f"let r=Row(other:{other},pos:{dest});")
        yield probe(f"copy-{dest}", dest, f"let a={row};let b=a;let p=b.pos;let r=Row(p,b.other);")
        yield probe(f"override-{dest}", dest, base + "let r=Row(pos:base.other,..base);")
        yield probe(f"old-{dest}", dest, base + "let r=Row(other:base.pos,..base);", "base.other")
        yield probe(f"retained-{dest}", dest, base + "let r=Row(pos:0,..base);", "r.other")
        yield probe(f"opaque-base-{dest}", dest, base + f"let r=Row(pos:{dest},..opaque(base));")
        mixed = f"let m=Mixed(other:{other},data:buf,pos:{dest},tag:some(false));"
        yield probe(f"generic-{dest}", dest, mixed + "let r=Mixed(tag:none,..m);", view="r.data")
        yield probe(f"generic-update-{dest}", dest, mixed +
                    "let r=Mixed(other:m.pos,pos:m.other,..m);", "r.other", "r.data")
        yield probe(f"reuse-{dest}", dest, f"if true {{let r=Row({other},0);let p=r.pos;}};"
                    f"let r={row};let p=r.pos;", "p")

    # A known branch selects one value. Otherwise each field must agree
    # independently. Unknown replacements and changing folds lose precision.
    yield probe("selected", 15, "let r=if false {Row(18,15)} else {Row(15,18)};")
    yield probe("agreed", 15, "let r=if cell(99)==0 {Row(15,18)} else {Row(15,19)};")
    yield probe("scalar-join", 15, "let r=Row(15,18);", "if cell(99)==0 {r.pos} else {15}")
    yield probe("match", 15, "let r=match some(18) {none {Row(18,0)} some(k) {Row(15,k)}};")
    yield probe("enum-match", 15, "let c=if cell(99)==0 {Choice.A(1)} else {if cell(99)==1 {Choice.B(2)} else {Choice.C(3)}};"
                "let r=match c {Choice.A(x) {Row(15,1)} Choice.B(x) {Row(15,2)} Choice.C(x) {Row(15,3)}};")
    yield probe("different", 18, "let r=if cell(99)==0 {Row(18,15)} else {Row(15,18)};")
    yield probe("unknown", 18, "let base=Row(15,0);let r=Row(pos:wrap_add(cell(99),18),..base);")
    yield probe("opaque", 18, "if true {let r=Row(15,0);};let r=opaque(Row(18,15));")
    yield probe("fold", 18, "let r=fold i in range(1) with x=Row(15,18) {Row(x.other,x.pos)};")
    yield probe("loan", 15, "let r=Row(14,4);", "15", "packed_slice(r.pos,r.other)")
    for p in (6, 7):
        yield probes.Case(f"word-{p}", p, probes.WORD, f"let r=Row({p},0);\n" +
                          probes.loan(f"let n=@packed_put_word(r.pos,{probes.NUMBER});"), DECLS)


def verify(compiler, host, tmp):
    programs = list(cases())
    assert len({case.name for case in programs}) == len(programs)
    changed = 0
    for case in programs:
        trace = case.trace()
        overlaps = trace[:4] != trace[4:8]
        # Only the caller can resolve the destination. Earlier markers
        # in the original ownership program are inside the helper.
        before, marker, after = case.program().rpartition("@")
        assert marker and after.startswith(("poke(", "packed_put_word("))
        marked = before.replace("@", "") + (marker if overlaps else "") + after
        path = tmp / f"{case.name}.oil"
        errors = checks.decisions(compiler, path, marked)
        assert not checks.check(compiler, path)
        assert len(errors) == int(overlaps), case.name
        if case.name == "payload.record-15":
            assert errors == [(checks.OVERLAP, 640)]
        checks.images(compiler, host, path, errors, output=trace)
        changed += overlaps
    return changed, len(programs) - changed


def limits(compiler, host, tmp):
    # Field eight uses the last available slot. Exercise both ends of the
    # workspace and ensure that position zero is distinct from unknown.
    pad = "".join(f"let k{i}=0;" for i in range(54))
    for start, adjacent in ((0, 1), (33554431, 33554430)):
        for dest, decoy in ((start, adjacent), (adjacent, start)):
            overlap = dest == start
            marked = f"""record Wide(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64);
{probes.PRELUDE}
fn main()->unit needs{{native,stdout}}{{
    let init=packed_set({start},65);
    borrow v=packed_slice({start},1);
    {pad}
    let w=Wide(h:{dest},b:0,c:0,d:0,e:0,f:0,g:0,a:{decoy});
    print(value(slice_get(v,0)));
    if {'@' if overlap else ''}packed_set(w.h,33)!=33 {{process_exit(3)}};
    print(value(slice_get(v,0)))
}}
"""
            path = tmp / f"wide-{dest}.oil"
            errors = checks.decisions(compiler, path, marked)
            checks.images(compiler, host, path, errors, output=b"65\n33\n" if overlap else b"65\n65\n")


def diagnostics(compiler, tmp):
    # The borrow proof must not change ordinary scope or range checks.
    for name, body, message in [
        ("shadow", "if true {let @r=Row(18,0);};", "shadowed binding"),
        ("range", "let n=42@/r.pos;", "possible division by zero"),
    ]:
        src = DECLS + "\nfn main()->unit{let r=Row(15,0);" + body + "}\n"
        path = tmp / f"{name}.oil"
        path.write_text(src.replace("@", ""), encoding="ascii")
        for flags in ((), (checks.STRICT,)):
            issue, = checks.check(compiler, path, flags=flags)
            assert issue["message"] == message and issue["byte"] == issue["combinedByte"] == src.index("@"), issue


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?")
    parser.add_argument("--both", action="store_true")
    args = parser.parse_args()
    runners, _ = checks.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, configure the other CPU's emulator for --both")
    native = next(host for host, runner in runners.items() if not runner)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                checks.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            changes, controls = verify(compiler, host, tmp)
            limits(compiler, host, tmp)
            diagnostics(compiler, tmp)
            print(f"{host} {changes} mutations, {controls} stable controls, four boundary traces, "
                  "scope and range diagnostics verified", flush=True)


if __name__ == "__main__":
    main()
