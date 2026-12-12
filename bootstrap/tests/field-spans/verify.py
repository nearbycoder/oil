"""Check immutable field facts, scope exit and conservative joins on Linux."""
import argparse
from importlib import import_module
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, hosts

loans = import_module("loan-records.verify")
spans = import_module("strict-spans.verify")

DECLS = """record Pair<T>(a:T,b:T);
record Wide<T>(a:T,b:T,c:T,d:T,e:T,f:T,g:T,h:T);
enum Packet {A(slice),B(slice),C(slice),D(slice),E(slice),F(slice),G(slice),H(slice)}
"""
PAIR = "Pair(packed_slice(7,1),packed_slice(19,1))"
STORE = "let n=packed_set(7,1);"
ALIAS = "let _discard_write=^slice_put(p.b,i,1);"


def cases():
    # @ marks an overlap, ^ a shared origin. Unknown ranges cannot by
    # themselves establish an overlap, even if another arm was exact.
    for value, exact in [
        (f"if flag {{{PAIR}}} else {{Pair(packed_slice(7,1),s)}}", True),
        (f"if flag {{{PAIR}}} else {{Pair(s,s)}}", False),
        (f"if flag {{Pair(s,s)}} else {{{PAIR}}}", False),
        (f"if flag {{{PAIR}}} else {{Pair(packed_slice(19,1),s)}}", False),
        (f"if !false {{{PAIR}}} else {{Pair(s,s)}}", True),
        (f"fold j in range(i) with state={PAIR} {{Pair(s,s)}}", False),
        (f"opaque({PAIR})", False),
        (f"match some(1) {{none {{Pair(s,s)}} some(x) {{{PAIR}}}}}", True),
        (f"match Packet.B(s) {{Packet.B(x) if flag {{{PAIR}}} _ {{Pair(s,s)}}}}", False),
        (f"match Packet.H(s) {{Packet.B(x) {{Pair(s,s)}} _ {{{PAIR}}}}}", True),
    ]:
        write = STORE.replace("packed_set", "@packed_set") if exact else STORE
        yield f"let p={value};borrow v=p.a;{write}"

    # Reuse both the descriptor slot and the same nested continuation.
    yield f"if flag {{let p={PAIR};borrow v=p.a;}};let p=Pair(s,s);borrow v=p.b;" + STORE
    yield f"let p={PAIR};let r=Pair(a:packed_slice(i,1),..p);borrow v=r.a;" + STORE
    yield f"let p={PAIR};let r=Pair(a:packed_slice(i,1),..p);borrow v=p.a;let n=@packed_set(7,1);"
    yield f"let p={PAIR};borrow v=p.a;" + ALIAS.replace("^", "")
    yield "let p=Pair(s,s);borrow v=p.a;" + ALIAS
    for shared in (True, False):
        value = "Pair(x,x)" if shared else "Pair(x,y)"
        arm = f"let x=packed_slice(i,1);let y=packed_slice(19,1);{value}"
        yield f"let p=if flag {{{arm}}} else {{{arm}}};borrow v=p.a;" + (
            ALIAS if shared else ALIAS.replace("^", ""))

    # Independent alias groups must stay separate. The seventh and
    # eighth fields also exercise the highest temporary alias bit.
    arm = "let x=packed_slice(i,1);let y=packed_slice(19,1);Wide(x,x,s,s,s,s,y,y)"
    group = f"if flag {{{arm}}} else {{{arm}}}"
    for field, mark in [("a", ""), ("b", ""), ("g", "^")]:
        yield f"let p={group};borrow v=p.{field};let _discard_write={mark}slice_put(p.h,i,1);"
    yield f"let p=Wide(g:s,..{group});borrow v=p.g;let _discard_write=slice_put(p.h,i,1);"

    # A fixed tag can select the last variant and preserve the high
    # address bits. A guard on the selected tag need not succeed.
    yield """let r:result<Packet,Packet>=err(Packet.H(packed_slice(33554431,1)));
        let e=match r {err(x){x} ok(y){y}};
        let p=match e {Packet.A(x){Pair(s,x)} Packet.H(x){Pair(x,s)} _{Pair(s,s)}};
        borrow v=p.a;let n=@packed_set(33554431,1);"""
    yield """let e=Packet.B(packed_slice(7,1));
        let v=match e {Packet.B(x) if flag {x} Packet.B(y){s} _{s}};
        borrow b=v;""" + STORE


def probes():
    for i, body in enumerate(cases()):
        yield f"fn f{i}(i:u64,s:slice,flag:bool)->unit needs{{native}}{{{body}}}"
    for i, (tag, at, mark) in enumerate([("ok", 7, "@"), ("ok", 8, ""), ("err", 7, "")]):
        yield f"""fn via_try{i}()->result<u64,slice> needs{{native}}{{
            let p={PAIR};let r:result<slice,slice>={tag}(p.a);
            let v=try r;borrow a=v;ok({mark}packed_set({at},1))}}"""
    yield """fn reuse(r:result<slice,u64>)->result needs{native}{
        if true {let old=packed_slice(7,1);};
        let v=try r;borrow a=v;ok(packed_set(7,1))}"""
    # The last of eight fields occupies slot 63. Use it as a writer
    # because a new borrow binding would itself require one more slot.
    pad = "".join(f"let k{i}=0;" for i in range(55))
    args = ",".join(f"packed_slice({i},1)" for i in range(8))
    for i, mark in [(6, ""), (7, "@")]:
        yield f"""fn wide{i}()->result needs{{native}}{{
            {pad}borrow v=packed_slice({i},1);let p=Wide({args});{mark}slice_put(p.h,0,1)}}"""


def verify(compiler, path):
    source = DECLS + "fn main()->unit{}\n"
    errors = []
    rows = list(probes())
    for row in rows:
        for mark, message in [("@", spans.OVERLAP), ("^", spans.ORIGIN)]:
            if mark in row:
                before, after = row.split(mark)
                errors.append((message, len(source + before)))
                row = before + after
        source += row + "\n"
    # A forward dependency forces a retry before checking later probes.
    source += "fn opaque(p:Pair<slice>)->Pair<slice>{p}\n"
    path.write_text(source, encoding="ascii")
    for flags in [(), ("--must-use",)]:
        spans.check(compiler, path, "--all", *flags)
        spans.check(compiler, path, "--all", spans.STRICT, *flags, expected=errors)
    return len(rows), len(errors)


def escaped_alias(compiler, host, path):
    # No exact range is available. Both projections still name the same
    # descriptor, even after the locals inside the arms have expired.
    source = """record Pair<T>(a:T,b:T);
fn main()->unit needs{native,stdout}{
    let p=if cell(42)==0 {
        let s=packed_slice(cell(42),1);Pair(s,s)
    } else {
        let t=packed_slice(19,1);Pair(t,t)
    };
    let init=packed_set(0,65);
    borrow v=p.a;
    let _discard_write=slice_put(p.b,cell(43),66);
    match slice_get(v,0){ok(n){print(n)} err(e){process_exit(1)}}
}"""
    path.write_text(source, encoding="ascii")
    for strict in (False, True):
        issue, _ = loans.execute(compiler, host, path, b"66\n", strict)
        if strict:
            assert issue == (spans.ORIGIN, source.index("slice_put")), issue


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stages", type=Path, nargs="?")
    parser.add_argument("--both", action="store_true")
    args = parser.parse_args()
    runners, _ = hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, configure the other CPU's emulator for --both")
    native = next(host for host, runner in runners.items() if not runner)
    boot = HERE.parents[1]
    with tempfile.TemporaryDirectory() as tmp:
        for host, runner in runners.items():
            stage = (args.stages or Path(tmp)).resolve() / f"oil-{host}"
            if not args.stages:
                build([boot / "seeds" / f"oil-{native}"], boot / "oil.oil", stage, host)
            compiler = [*runner, stage]
            count, rejected = verify(compiler, Path(tmp) / "fields.oil")
            escaped_alias(compiler, host, Path(tmp) / f"escaped-{host}.oil")
            print(f"{host} {count} field probes, {rejected} strict rejections, escaped alias verified")


if __name__ == "__main__":
    main()
