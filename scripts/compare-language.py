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
ROW = "record Row(n:option<u64>,flag:option<bool>,name:option<bytes>,d:u8); "
WIDE = "record Wide(a:option<u64>,b:option<bool>,c:option<bytes>,d:option<bool>); "
# Two parameters and six copies of an eight-word record fill all 64 slots.
COPIES = WIDE + "fn copy(a:Wide,b:Wide)->Wide{" + "".join(f"let x{i}=a;" for i in range(6))
COMMON = {
    "Enum": Probe("enum Switch{On(bool),Off(u64)} fn main()->unit{"
                  "let b=match Switch.On(true){Switch.Off(n){n>0} Switch.On(x){x}};}"),
    "Ordered enum guards": Probe(guarded("V.N(n) if n==1{7} V.N(n) if n>0{84/n} V.N(n){0}")),
    "Final wildcard": Probe(guarded("V.N(n) if n>0{84/n} _{7}")),
    "Guard failure and uncovered tag": Probe("const ZERO:u64=0; enum V{N(u64),Empty(bool)} "
                                             "fn f(v:V)->u64{match v{V.N(n) if ZERO<n{84/n} _{0}}} "
                                             "fn main()->unit{}"),
    "Only wildcard": Probe(guarded("_{42}")),
    "Duplicate wildcard": Probe(guarded("V.N(n) if n>0{n} _{0} _{1}"), "duplicate wildcard arm", "E024"),
    "Guard binding in wildcard": Probe(guarded("V.N(n) if n>0{n} _{n}"), "unknown binding", "E014"),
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
    "Optional record field": Probe("record A(n:option<u64>);fn main()->unit{let a=A(some(4));"
                                   "let b=A(n:none,..a);let n=match b.n{some(x){x}none{0}};}"),
    "Mixed optional fields": Probe(ROW + "fn clear(r:Row)->Row{Row(name:none,flag:some(false),..r)} "
                                   'fn main()->unit{let r=Row(name:some(""),d:1,n:some(18446744073709551615),'
                                   "flag:none);let label:option<bytes>=clear(r).name;}"),
    "Optional field in fold": Probe("record A(n:option<u64>); fn main()->unit{"
                                    "let r=fold i in range(2) with a=A(none){A(n:some(i),..a)};}"),
    "Wrong optional field type": Probe("record A(n:option<bool>);fn main()->unit{let a=A(some(1));}",
                                       "record field type mismatch", "E020"),
    "Wrong optional field update": Probe(ROW + "fn f(r:Row)->Row{Row(n:r.flag,..r)} fn main()->unit{}",
                                         "record field type mismatch", "E020"),
    "Wrong projected option type": Probe(ROW + "fn f(r:Row)->option<bool>{r.n} fn main()->unit{}",
                                         "return type mismatch", "E020"),
    "Try on optional field": Probe(ROW + "fn f(r:Row)->result{let n=try r.n;ok(n)} fn main()->unit{}",
                                   "try expects result", "E020"),
    "Missing none on field": Probe(ROW + "fn f(r:Row)->u64{match r.n{some(n){n}}} fn main()->unit{}",
                                   "missing match arm", "E024"),
    "Stale divisor after update": Probe(ROW + "fn f(r:Row)->u64{if r.d>0{let s=Row(n:none,d:0,..r);"
                                         "42/s.d}else{0}} fn main()->unit{}", "possible division by zero", "E041"),
    "Narrow option payload": Probe("record A(n:option<u8>); fn main()->unit{}",
                                   "invalid option payload type", "E002"),
    "Nested option payload": Probe("record A(n:option<option<bool>>); fn main()->unit{}",
                                   "invalid option payload type", "E002"),
    "Ninth record word": Probe("record A(a:option<bool>,b:option<u64>,c:option<bytes>,d:option<bool>,e:u8);"
                               "fn main()->unit{}", "too many record words", "E002"),
    "Full option record budgets": Probe(COPIES + "x5} fn main()->unit{}"),
    "Seventeenth parameter word": Probe(WIDE + "fn f(a:Wide,b:Wide,x:bool)->Wide{a} fn main()->unit{}",
                                        "too many argument slots", "E022"),
    "Sixty-fifth live slot": Probe(COPIES + "let extra=1;x5} fn main()->unit{}",
                                   "too many local slots (limit 64)", "E022"),
    "Checked constants": Probe("const WORD:u64=4; const LIMIT:u64=2*WORD; "
                               "fn main()->unit{let n:u64[0..=LIMIT]=WORD;}"),
    "Constant precedence": Probe("const STEP:u64[14..=14]=2+3*4; fn main()->unit{}"),
    "Imported constant in bounds": Probe("use units; const SIZE:u64=WORD*2; "
                                         "fn offset(n:u8[WORD..=SIZE])->u8[0..=SIZE-WORD]{n-WORD} "
                                         "fn main()->unit{let n=offset(SIZE);}"),
    "Constant and field label": Probe("const N:u64=4; record R(N:u8[0..=N]); fn main()->unit{let r=R(N:N);}"),
    "Constant guard on field": Probe("const ZERO:u64=0; record R(d:u8); "
                                     "fn q(r:R)->u64{if ZERO<r.d{84/r.d}else{0}} fn main()->unit{}"),
    "Guard on different record": Probe("const ZERO:u64=0; record R(d:u8); "
                                       "fn q(r:R,s:R)->u64{if ZERO<r.d{84/s.d}else{0}} fn main()->unit{}",
                                       "possible division by zero", "E041"),
    "Forward constant": Probe("const N:u64=M; const M:u64=1; fn main()->unit{}", "unknown constant", "E014"),
    "Shadowed constant": Probe("const N:u64=4; fn f(N:u64)->u64{N} fn main()->unit{}",
                               "shadowed binding", "E010"),
    "Call in initializer": Probe("const N:u64=wrap_add(1,2); fn main()->unit{}",
                                 "call in constant expression", "E002"),
    "Constant outside range": Probe("const N:u64[1..=3]=4; fn main()->unit{}",
                                    "constant outside declared range", "E020"),
    "Oversized computed bound": Probe("const N:u64=2; record R(d:u8[0..=128*N]); fn main()->unit{}",
                                      "integer bound exceeds type", "E002"),
    "Zero divisor in bound": Probe("const N:u64=2; fn f(x:u8[0..=3/(N-2)])->u8{x} fn main()->unit{}",
                                   "possible division by zero", "E041"),
    "Intermediate constant overflow": Probe("const N:u64=(18446744073709551615+1)-1; fn main()->unit{}",
                                            "possible addition overflow", "E040"),
    "Exact remainder divisor": Probe("fn q()->u64[1..=1]{1/(3%2)} fn main()->unit{}"),
    "Singleton mask": Probe("fn q(a:u64[7..=7])->u64[1..=1]{a&1} fn main()->unit{}"),
    "Varying mask": Probe("fn q(a:u64[6..=7])->u64[1..=1]{a&1} fn main()->unit{}",
                          "return outside declared range", "E020"),
    "Exact zero divisor": Probe("fn q()->u64{1/(4%2)} fn main()->unit{}", "possible division by zero", "E041"),
}

LINUX = {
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
    "Optional field in generic record": Probe("record Box<T>(val:T,n:option<bool>);"
                                              "fn main()->unit{let b=Box(true,none);}"),
    "Type parameter as option payload": Probe("record Box<T>(v:T,more:option<T>);"
                                             "fn main()->unit{let b=Box(true,none);}", "invalid option payload type"),
    "Option as type argument": Probe("record Box<T>(v:T);fn main()->unit{let b=Box(some(true));}",
                                     "invalid type argument"),
    "Option record in enum": Probe("record R(n:option<u64>);enum E{A(R)} "
                                   "fn f(e:E)->option<u64>{match e{E.A(r){r.n}}} fn main()->unit{}"),
    "Option record in typed result": Probe("record R(n:option<u64>);fn f()->result<R,bool>{ok(R(none))} "
                                           "fn main()->unit{}"),
    "Nine scalar fields": Probe("record R(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64,i:u64);"
                                "fn main()->unit{}", "too many record fields"),
    "Conflicting generic fields": Probe(PAIR + "fn main()->unit{let p=Pair(1,false);}",
                                        "type argument mismatch"),
    "Changed type in full update": Probe(PAIR + "fn main()->unit{let p=Pair(1,2);"
                                         "let q=Pair(a:true,b:false,..p);}", "record update base type mismatch"),
    "Reused local type parameter": Probe(PAIR + "record Box<T>(item:T); fn get<T>(b:Box<T>)->T{b.item} "
                                         "fn main()->unit{let p=Pair(true,false);let n:u64=get(Box(2));}"),
    "Type parameter before record": Probe(PAIR + "record T(n:u64); fn main()->unit{}", "invalid type parameter"),
    "Type parameter before enum": Probe(PAIR + "enum T{N(u64)} fn main()->unit{}", "invalid type parameter"),
    "Type parameter before imported constant": Probe("use pair; use names; fn main()->unit{}",
                                                     "invalid type parameter"),
    "Type parameter after imported constant": Probe("use names; use pair; fn main()->unit{}",
                                                    "invalid type parameter"),
    "Full-width i64": Probe("fn id(x:i64)->i64{x} fn main()->unit needs{stdout}{"
                            "print(id(-9223372036854775808));print(id(9223372036854775807))}"),
    "Checked i64 arithmetic": Probe("fn scale(x:i64[-5..=5])->i64[-1..=3]{(x*2+3)/4} fn main()->unit{}"),
    "Negative i64 remainder": Probe("fn rem()->i64[-1..=-1]{-7%3} fn main()->unit{}"),
    "Guarded i64 increment": Probe("fn next(x:i64)->i64{if 9223372036854775807>x{x+1}else{x}} fn main()->unit{}"),
    "Guarded i64 division": Probe("fn q(d:i64)->i64{if d>0{42/d}else{0}} fn main()->unit{}"),
    "Guarded i64 field and wildcard": Probe("record R(x:i64); enum E{A(R),B(bool)} "
                                            "fn f(e:E)->i64{match e{E.A(r) if r.x<0{r.x+1} _{0}}} "
                                            "fn main()->unit{}"),
    "Out-of-range i64 argument": Probe("fn f(x:i64[-2..=2])->i64{x} fn main()->unit{let n=f(-3);}",
                                       "argument outside declared range"),
    "Below i64 minimum": Probe("fn f()->i64{-9223372036854775809} fn main()->unit{}", "i64 literal out of range"),
    "Possible i64 overflow": Probe("fn next(x:i64)->i64{x+1} fn main()->unit{}", "possible i64 overflow"),
    "Minimum i64 divided by -1": Probe("fn f()->i64{-9223372036854775808/-1} fn main()->unit{}",
                                       "possible i64 overflow"),
    "Minimum i64 modulo -1": Probe("fn f()->i64{-9223372036854775808%-1} fn main()->unit{}",
                                    "possible i64 overflow"),
    "Disjoint i64 divisor range": Probe("fn q(d:i64)->i64{if d!=0{42/d}else{0}} fn main()->unit{}",
                                        "possible division by zero"),
    "Mixed i64 and u64": Probe("fn add(x:i64,y:u64)->i64{x+y} fn main()->unit{}", "operator type mismatch"),
    "Signed i32": Probe("fn identity(x:i32)->i32{x} fn main()->unit{}"),
    "Widen signed difference": Probe("fn diff(a:i8,b:i8)->i16{a-b} fn main()->unit{}"),
    "Negate signed subrange": Probe("fn neg(x:i16[-32767..=32767])->i16{-x} fn main()->unit{}"),
    "Overflow signed i8": Probe("fn clip()->i8{128} fn main()->unit{}", "return outside declared range"),
}

OBSERVE = {
    "Float f32": Probe("fn identity(x:f32)->f32{x} fn main()->unit{}"),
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
        path.with_name("units.oil").write_text("const WORD:u64=4;\n")
        path.with_name("pair.oil").write_text(PAIR + "\n")
        path.with_name("names.oil").write_text("const T:u64=1;\n")
        for name, probe in {**COMMON, **LINUX, **OBSERVE}.items():
            path.write_text(probe.source + "\n")
            diagnostics = [check(command, path) for command in builds.values()]
            outcomes = ["Accept" if issue is None else "Reject" for issue in diagnostics]
            print("|", name, "|", " | ".join(outcomes), "|")
            if any(issue != diagnostics[1] for issue in diagnostics[2:]):
                raise SystemExit(f"Linux seeds disagree on {name}: {diagnostics[1:]}")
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
