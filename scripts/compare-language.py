"""Compare the reference checker and Linux seeds on identical small programs.

COMMON requires shared acceptance or the expected diagnostic in each checker.
LINUX checks seed semantics while reporting reference results without pinning
missing syntax. OBSERVE allows either outcome. Linux seeds must always agree.
"""

import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]


class Probe(NamedTuple):
    source: str
    # An empty expectation means success. Seed diagnostic categories are
    # broad, so compare the message there and the code in the reference CLI.
    linux_message: str = ""
    reference_code: str = ""


def guarded(arms):
    return "enum V{N(u64)} fn f(v:V)->u64{match v{" + arms + "}} fn main()->unit{}"


POINT = "record P(x:u64,y:u64); "
PAIR = "record Pair<T>(a:T,b:T); "
COMMON = {
    "Enum": Probe("enum Switch{On(bool),Off(u64)} fn main()->unit{"
                  "let b=match Switch.On(true){Switch.Off(n){n>0} Switch.On(x){x}};}"),
    "Ordered enum guards": Probe(guarded("V.N(n) if n==1{7} V.N(n) if n>0{84/n} V.N(n){0}")),
    "Final wildcard": Probe(guarded("V.N(n) if n>0{84/n} _{7}")),
    "Only wildcard": Probe(guarded("_{42}")),
    "Guarded wildcard": Probe(guarded("_ if true{0}"), "wildcard arm cannot have a guard", "E002"),
    "Wildcard payload": Probe(guarded("_(name){0}"), "wildcard arm takes no payload", "E002"),
    "Misplaced wildcard": Probe(guarded("_{0} V.N(n){n}"), "wildcard arm must be last", "E024"),
    "Unreachable wildcard": Probe(guarded("V.N(n){n} _{0}"), "unreachable wildcard arm", "E024"),
    "Wildcard on result": Probe("fn main()->unit{match ok(0){_{}}}", "wildcard arm requires enum", "E024"),
    "Wildcard on option": Probe("fn main()->unit{match some(0){_{}}}", "wildcard arm requires enum", "E024"),
    "Missing fallback": Probe(guarded("V.N(n) if true{n}"), "missing match arm", "E024"),
    "Guard after fallback": Probe(guarded("V.N(n){0} V.N(n) if n>0{n}"),
                                  "duplicate match arm", "E024"),
    "Non-boolean guard": Probe(guarded("V.N(n) if n{1} V.N(n){0}"), "expected bool", "E020"),
    "Unproved fallback divisor": Probe(guarded("V.N(n) if n==0{0} V.N(n){84/n}"),
                                       "possible division by zero", "E041"),
    "Record": Probe(POINT + "fn main()->unit{let p=P(2,4);let x=p.x;}"),
    "Labeled constructor": Probe(POINT + "fn main()->unit{let p=P(y:2,x:1);}"),
    "Duplicate field": Probe(POINT + "fn main()->unit{let p=P(x:1,x:2);}",
                             "duplicate record field", "E023"),
    "Labeled update": Probe(POINT + "fn main()->unit{let q=P(y:7,..origin());} fn origin()->P{P(2,3)}"),
    "Update base before field": Probe(POINT + "fn main()->unit{let p=P(1,2);let q=P(..p,y:3);}",
                                      "record update base must be last", "E023"),
    "Wrong update base type": Probe("record P(x:u64); record Q(x:u64); fn main()->unit{let p=P(x:7,..Q(2));}",
                                    "record update base type mismatch", "E020"),
    "Out-of-range field update": Probe("record P(x:u8); fn main()->unit{let p=P(x:256,..P(1));}",
                                       "field outside declared range", "E020"),
    "Sibling import": Probe("use math; fn main()->unit{let x=seven();}"),
    "Forward call": Probe("fn main()->unit{let x=seven();} fn seven()->u64{7}"),
    "Forward call from import": Probe("use dep; fn main()->unit{let n=first();} fn later()->u8{7}"),
    "Forward narrow signature": Probe("fn main()->unit{let n:u8=later(255);} fn later(x:u8)->u8{x}"),
    "Invalid forward argument": Probe("fn main()->unit{let n=later(256);} fn later(x:u8)->u8{x}",
                                      "argument outside declared range", "E020"),
    "Direct recursion": Probe("fn next(x:u64)->u64{next(x)} fn main()->unit{}",
                              "recursive call cycle", "E013"),
    "Mutual recursion": Probe("fn a()->u64{b()} fn b()->u64{a()} fn main()->unit{}",
                              "recursive call cycle", "E013"),
    "Range parameter": Probe("fn score(x:u64[0..=10])->u64{x+1} fn main()->unit{}"),
    "Narrow unsigned": Probe("fn sum(x:u8,y:u16)->u32{x+y} fn main()->unit{let z:u32=sum(255,65535);}"),
    "Possible u8 overflow": Probe("fn next(x:u8)->u8{x+1} fn main()->unit{}",
                                  "return outside declared range", "E020"),
    "Out-of-range u16": Probe("fn main()->unit{let x:u16=65536;}",
                              "binding outside declared range", "E020"),
    "Oversized u32 bound": Probe("fn f(x:u32[1..=4294967296])->u64{x} fn main()->unit{}",
                                 "integer bound exceeds type", "E002"),
    "Guarded division": Probe("fn avg(x:u64,y:u64)->u64{if y>0{x/y}else{0}} fn main()->unit{}"),
    "Unguarded division": Probe("fn avg(x:u64,y:u64)->u64{x/y} fn main()->unit{}",
                                "possible division by zero", "E041"),
    "Undeclared stdout": Probe("fn main()->unit{print(1)}", "missing effect", "E030"),
    "While loop": Probe("fn main()->unit{while false{}}"),
    "Loop exits": Probe("fn main()->unit{while true{for i in range(2){if i==0{continue};break};break}}"),
    "Break outside loop": Probe("fn main()->unit{break}", "loop control outside loop", "E025"),
    "Continue outside loop": Probe("fn main()->unit{continue}", "loop control outside loop", "E025"),
    "Continue across fold": Probe("fn main()->unit{while false{let x=fold i in range(1) with a=0{continue;a};}}",
                                  "loop control cannot cross fold", "E025"),
    "Break with pending value": Probe("fn main()->unit{while false{let x=1+if true{break;0}else{2};}}",
                                      "loop control with pending operands", "E025"),
    "Full-width success": Probe("fn id(x:u64)->result{ok(x)} fn main()->unit{let r=id(18446744073709551615);}"),
    "Try binding": Probe("fn first()->result{ok(1)} fn second()->result{let x=try first();ok(x)} "
                         "fn main()->unit{}"),
    "Scalar option": Probe("fn main()->unit{let v:option<u64>=some(0);"
                           "let n=match v{some(x){x} none{7}};}"),
    "Missing none arm": Probe("fn main()->unit{let v:option<u64>=some(0);"
                              "let n=match v{some(x){x}};}", "missing match arm", "E024"),
}

LINUX = {
    "Checked constants": Probe("const WORD:u64=4; const LIMIT:u64=2*WORD; "
                               "fn main()->unit{let n:u64[0..=LIMIT]=WORD;}"),
    "Forward constant": Probe("const N:u64=M; const M:u64=1; fn main()->unit{}", "unknown constant"),
    "Intermediate constant overflow": Probe("const N:u64=(18446744073709551615+1)-1; fn main()->unit{}",
                                            "possible addition overflow"),
    "Record in enum": Probe("record P(x:u64); enum Event{Move(P)} "
                            "fn main()->unit{let x=match Event.Move(P(2)){Event.Move(p){p.x}};}"),
    "Typed result": Probe("record Point(x:u64); fn point()->result<Point,bytes>{ok(Point(1))} "
                          "fn main()->unit{}"),
    "Typed recovery": Probe('fn f(n:u64,s:bool)->result<u64,bytes>{err("missing")} '
                            'fn g(e:bytes,s:bool)->result<u64,bytes>{ok(len(e))} '
                            'fn main()->unit{let r=run(recover(defer(f,1),g),false);}'),
    "Borrowed slice": Probe("fn size(borrow data:slice)->u64{slice_len(data)} fn main()->unit{}"),
    "Borrow escape": Probe("fn escape(borrow data:slice)->result<slice,bool>{ok(data)} fn main()->unit{}",
                           "result payload type mismatch"),
    "Generic function": Probe("fn keep<T,U>(x:T,y:U)->T{x} fn main()->unit{let answer:u64=keep(42,true);}"),
    "Generic mismatch": Probe("fn pick<T>(x:T,y:T)->T{x} fn main()->unit{let answer=pick(42,true);}",
                              "type argument mismatch"),
    "Generic result": Probe("fn relay<T,E>(r:result<T,E>)->result<T,E>{let x=try r;ok(x)} "
                            "fn main()->unit{let r:result<bool,bytes>=ok(true);let s=relay(r);}"),
    "Hidden error mismatch": Probe("fn pair<T,E>(x:result<T,E>,y:result<T,E>)->result<T,E>{x} "
                                   "fn main()->unit{let a:result<bool,bytes>=ok(true);"
                                   "let b:result<bool,u64>=ok(false);let c=pair(a,b);}",
                                   "type argument mismatch"),
    "Generic record": Probe(PAIR + "fn main()->unit{let p:Pair<bool>=Pair(true,false);}"),
    "Generic record update": Probe(PAIR + "fn main()->unit{let p=Pair(1,2);let q=Pair(b:4,..p);}"),
    "Conflicting generic fields": Probe(PAIR + "fn main()->unit{let p=Pair(1,false);}",
                                        "type argument mismatch"),
    "Changed type in full update": Probe(PAIR + "fn main()->unit{let p=Pair(1,2);"
                                         "let q=Pair(a:true,b:false,..p);}", "record update base type mismatch"),
}

OBSERVE = {
    "Signed integer": Probe("fn identity(x:i32)->i32{x} fn main()->unit{}"),
    "Float": Probe("fn identity(x:f32)->f32{x} fn main()->unit{}"),
}


def compilers():
    yield "Reference", [ROOT / "target/release/oil"]
    host = platform.machine()
    for arch, machine in (("x64", "x86_64"), ("arm64", "aarch64")):
        command = [ROOT / f"bootstrap/seeds/oil-linux-{arch}"]
        if host != machine:
            emulator = os.environ.get("QEMU_" + machine.upper())
            if not emulator:
                continue
            command.insert(0, emulator)
        yield arch, command


def check(command, path):
    result = subprocess.run([*command, "check", path, "--json"], capture_output=True, timeout=10)
    if result.returncode not in (0, 1, 2):
        result.check_returncode()
    report = json.loads(result.stdout)
    ok = result.returncode == 0
    if report["ok"] is not ok or bool(report["diagnostics"]) == ok:
        raise ValueError(f"inconsistent checker output from {command}")
    return None if ok else report["diagnostics"][0]


def main():
    builds = dict(compilers())
    if len(builds) < 2:
        raise SystemExit("Use Linux x64 or ARM64, or set QEMU_AARCH64 or QEMU_X86_64.")
    print("| Probe | " + " | ".join(builds) + " |")
    print("|---" * (len(builds) + 1) + "|")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "app.oil"
        path.with_name("math.oil").write_text("fn seven()->u64{7}\n")
        path.with_name("dep.oil").write_text("fn first()->u8{later()}\n")
        for name, probe in {**COMMON, **LINUX, **OBSERVE}.items():
            path.write_text(probe.source + "\n")
            diagnostics = [check(command, path) for command in builds.values()]
            outcomes = ["Accept" if issue is None else "Reject" for issue in diagnostics]
            print("|", name, "|", " | ".join(outcomes), "|")
            if len(set(outcomes[1:])) != 1:
                raise SystemExit(f"Linux seeds disagree on {name}")
            for label, issue in zip(builds, diagnostics):
                if label == "Reference":
                    if name not in COMMON:
                        continue
                    field, expected = "code", probe.reference_code
                else:
                    if name in OBSERVE:
                        continue
                    field, expected = "message", probe.linux_message
                actual = issue[field] if issue else ""
                if actual != expected:
                    raise SystemExit(f"{label}, {name}: expected {expected or 'success'}, got {issue}")


if __name__ == "__main__":
    main()
