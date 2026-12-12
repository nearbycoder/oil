"""Check precise strict loan diagnostics and traces for guarded enum payloads."""
import argparse
from importlib import import_module
from pathlib import Path
import runpy
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
# Reuse the executable, map and diagnostic checks, and the byte oracle.
helpers = import_module("helper-loans.verify")
probes = runpy.run_path(str(HERE.parent / "ownership-probes/programs.py"))
Case, loan = probes["Case"], probes["loan"]
DECLS = """enum Cmd {
    Other(u64), Flag(bool), Data(slice), Text(bytes),
    A(u64), B(u64), C(u64), Store(u64)
}
fn poke(p:u64)->u64 needs{native}{packed_set(p,33)}
fn relay(p:u64)->u64 needs{native}{poke(wrap_add(p,1))}
fn opaque(p:u64)->u64{p}"""


def writes():
    # Store is the eighth tag. Test the exact lower and upper boundaries
    # and reverse the order of declaration, matching and argument use.
    for p in (13, 14, 17, 18):
        mark = "@" if 14 <= p < 18 else ""
        yield f"boundary-{p}", p, f"""let n={p};let c=Cmd.Store(n);let copy=c;
            match copy {{Cmd.Store(q) if 33=={mark}poke((q)) {{}}
                Cmd.Other(q) if poke(q)==33 {{process_exit(3)}} _ {{process_exit(4)}}}};"""
    yield "false-after-write", 15, """match Cmd.Store(15) {
        Cmd.Store(q) if @poke(q)==0 {process_exit(3)} _ {}};"""
    yield "interleaved", 15, """match Cmd.Other(15) {
        Cmd.Other(q) if false {process_exit(3)}
        Cmd.Store(q) if poke(q)==33 {process_exit(4)}
        Cmd.Other(next) if true && @poke(next)==33 {} _ {process_exit(5)}};"""
    yield "failed-test", 15, """match Cmd.Store(15) {
        Cmd.Store(q) if 15>q {process_exit(3)}
        Cmd.Store(q) if q<=15 && @poke(q)==33 {} _ {process_exit(4)}};"""
    yield "negated-fallthrough", 15, """match Cmd.Store(15) {
        Cmd.Store(q) if !(q==15) {process_exit(3)}
        Cmd.Store(q) if @poke(q)==33 {} _ {process_exit(4)}};"""
    yield "oob-compare", 15, """match Cmd.Store(15) {
        Cmd.Store(q) if q==33554433 {process_exit(3)}
        Cmd.Store(q) if @poke(q)==33 {} _ {process_exit(4)}};"""
    yield "other-uncond", 15, """match Cmd.Store(15) {
        Cmd.Other(q) {process_exit(3)}
        Cmd.Store(q) if @poke(q)==33 {} _ {process_exit(4)}};"""
    yield "unknown-guard", 15, """match Cmd.Store(15) {
        Cmd.Store(q) if cell(100)==1 {process_exit(3)}
        Cmd.Store(q) {let copy=q;let n=@poke(copy);} _ {process_exit(4)}};"""
    yield "nested", 15, """match Cmd.Store(15) {
        Cmd.Store(q) if match Cmd.Other(q) {
            Cmd.Other(p) if false || @poke(p)==33 {true} _ {false}
        } {} _ {process_exit(3)}};"""
    yield "guard-body", 15, """match Cmd.Store(14) {
        Cmd.Store(q) if !false {let n=@relay(q);} _ {process_exit(3)}};"""
    yield "direct", 15, """match Cmd.Store(15) {
        Cmd.Store(q) if @packed_set(q,33)==33 {} _ {process_exit(3)}};"""
    yield "result", 15, """let r:result<Cmd,Cmd>=err(Cmd.Store(15));
        let c=match r {ok(x){x} err(y){y}};
        match c {Cmd.Store(q) if @poke(q)==33 {} _ {process_exit(3)}};"""
    yield "agree", 15, """let c=if cell(100)==0 {Cmd.Store(15)} else {Cmd.Store(15)};
        match c {Cmd.Store(q) if @poke(q)==33 {} _ {process_exit(3)}};"""
    yield "disagree", 18, """let c=if cell(100)==0 {Cmd.Store(18)} else {Cmd.Store(15)};
        match c {Cmd.Store(q) if poke(q)==33 {} _ {process_exit(3)}};"""
    yield "reuse", 18, """match Cmd.Store(15) {Cmd.Store(q) {} _ {}};
        match Cmd.Store(opaque(18)) {Cmd.Store(q) if poke(q)==33 {} _ {process_exit(3)}};"""
    # buf and view occupy the first two slots. The payload gets slot 63.
    pad = "".join(f"let pad{i}=0;" for i in range(61))
    yield "slot-63", 15, pad + """match Cmd.Store(15) {
        Cmd.Store(q) if @poke(q)==33 {} _ {process_exit(3)}};"""


def skipped():
    for name, value in (("other", "Other(15)"), ("bool", "Flag(true)"),
                        ("slice", "Data(buf)"), ("bytes", 'Text("x")')):
        yield name, f"""match Cmd.{value} {{
            Cmd.Store(q) if poke(q)==33 {{process_exit(3)}} _ {{}}}};"""
    yield "false-body", """match Cmd.Store(15) {
        Cmd.Store(q) if false {let n=poke(q);} _ {}};"""
    yield "already-selected", """match Cmd.Store(15) {
        Cmd.Store(q) if true {} Cmd.Store(q) if poke(q)==33 {process_exit(3)} _ {}};"""
    for i, test in enumerate(("q==15", "16!=q", "15<=q", "q>=15", "q<16", "16>q")):
        yield f"earlier-test-{i}", f"""match Cmd.Store(15) {{
            Cmd.Store(q) if {test} {{}} Cmd.Store(q) if poke(q)==33 {{process_exit(3)}} _ {{}}}};"""
    yield "false-test", """match Cmd.Store(15) {
        Cmd.Store(q) if q!=15 && poke(q)==33 {process_exit(3)} _ {}};"""
    yield "negated-skip", """match Cmd.Store(15) {
        Cmd.Store(q) if !(q==15) && poke(q)==33 {process_exit(3)} _ {}};"""
    yield "negated-earlier", """match Cmd.Store(15) {
        Cmd.Store(q) if !(q!=15) {} Cmd.Store(q) if poke(q)==33 {process_exit(3)} _ {}};"""
    yield "short-and", """match Cmd.Store(15) {
        Cmd.Store(q) if false && poke(q)==33 {process_exit(3)} _ {}};"""
    yield "short-or", """match Cmd.Store(15) {
        Cmd.Store(q) if true || poke(q)==33 {} Cmd.Store(q) {let n=poke(q);} _ {}};"""
    yield "inner-if", """match Cmd.Store(15) {
        Cmd.Store(q) if if true {false} else {poke(q)==33} {process_exit(3)} _ {}};"""


def programs():
    for case in probes["cases"]():
        if case.name.startswith("payload.guard-"):
            # Pin the outer call, removing the marker on the helper's store.
            marked = case.program().replace("@packed_set", "packed_set")
            if case.start == 18:
                marked = marked.replace("@poke", "poke")
            yield case.name, marked, case.trace()
    for name, p, action in writes():
        case = Case(name, p, b"!", loan(action), DECLS)
        yield name, case.program(), case.trace()
    for name, action in skipped():
        case = Case(name, 18, b"!", loan(action + "\nlet tail=poke(18);"), DECLS)
        yield name, case.program(), case.trace()
    for timing in ("before", "after"):
        action = "match Cmd.Store(15) {Cmd.Store(q) if poke(q)==33 {} _ {process_exit(3)}};"
        samples = "if true {borrow v=buf;sample(v);sample(v)};"
        body = action + samples if timing == "before" else samples + action
        case = Case(timing, 15, b"!", body, DECLS, timing=timing)
        yield timing, case.program(), case.trace()


def preserved_errors():
    header = "enum Cmd {Store(u64)}\nfn poke(p:u64)->u64 needs{native}{packed_set(p,33)}\nfn main()->unit needs{native}{borrow v=packed_slice(14,4);"
    yield ("shadowed", header + "let q=18;match Cmd.Store(15){Cmd.Store(#q) if poke(q)==33 {} _{}}}",
           "name", "shadowed binding")
    yield ("range-div", header + "match Cmd.Store(15){Cmd.Store(q) if 15#/q==1 {} _{}}}",
           "range", "possible division by zero")


def verify_preserved(compiler, tmp):
    for name, marked, code, message in preserved_errors():
        at = marked.index("#")
        path = tmp / f"err-{name}.oil"
        path.write_text(marked.replace("#", "", 1))
        for flags in ((), ("--must-use",), (helpers.STRICT,), ("--must-use", helpers.STRICT)):
            rows = helpers.check(compiler, path, flags=flags)
            assert len(rows) == 1, (name, flags, rows)
            row = rows[0]
            assert (row["code"], row["message"], row["byte"], row["combinedByte"]) == (code, message, at, at), row
            assert row["file"] == str(path), row


def verify(compiler, host, tmp):
    rejected = passed = 0
    for name, marked, trace in programs():
        path = tmp / f"{name}.oil"
        assert marked.count("@") == int(trace[:4] != trace[4:8]), name
        errors = helpers.decisions(compiler, path, marked)
        assert not helpers.check(compiler, path)
        helpers.images(compiler, host, path, errors, output=trace)
        if errors:
            rejected += 1
        else:
            passed += 1
    verify_preserved(compiler, tmp)
    print(f"{host} verified {rejected} guarded writes, {passed} stable controls and 2 preserved diagnostics")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path)
    parser.add_argument("--both", action="store_true")
    args = parser.parse_args()
    runners, _ = helpers.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, configure the other CPU's emulator for --both")
    native = next(host for host, runner in runners.items() if not runner)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                helpers.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            verify([*runner, stage], host, tmp)


if __name__ == "__main__":
    main()
