#!/usr/bin/env python3
"""Run identical Oil fixtures against independent, fixed byte and diagnostic expectations."""

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GOOD = {
    "generic-option": b"7 unknown\n7 off\n7 on\n7 unknown\n7 off\nnorth\n",
    "checked-update": (b"aiviv ok 18446744073709551615 4 42\naiviv ok 42 4 18446744073709551615\n"
                       b"aiviv ok 1 42 7\naiv miss 18446744073709551615\n"
                       b"aiviv miss 4294967296\noriginal ok 1 4 7\n"),
    "indexed": (b"1 2 42 0 ok 42\n1 2 42 1 ok 2\n"
                b"1 2 42 18446744073709551615 miss 18446744073709551615\n"
                b"miss 3\nok 18446744073709551615\nmiss 4294967296\n"),
    "signed": (b"-3 -2\n3 2\n-4611686018427387904 0\n-1\n"
               b"-9223372036854775808\n9223372036854775807\n"),
    "signed-guards": b"-6\n10\n-1\n-1\n",
    "numbers": b"18446744073709551615\n0\n6148914691236517205\n0\n0\n1\n2\n3\n2\n1\n0\n",
    "flow": b"read step ok 42\nread err 41\n",
    "wide": (b"ok 9223372036854775808\nerr 9223372036854775808\n"
             b"ok 18446744073709551615\nerr 18446744073709551615\n"),
    "records": b"swapped 9 42\noriginal 42 9\n",
    "typed": b"41\n42\nmissing flag\nempty\n",
    "band": b"outside\ninside\ninside\noutside\nmissing reading\n",
    "labeled": b"14\n23\n23\n14\n14\n",
    "updates": (b"22 14 base visible 14 22\nvisible 7 11\n"
                b"visible 3 4\n18 15 base hidden 5 6\n42 base 6\n"),
    "guards": b">A0\n>AC7\n>AD0\n>ACD42\n>B1\n>B7\n",
    "guard-loop": b"42 accepted\n21 accepted\n14 accepted\ndone\n",
    "options": b"0\noff\n0\nno count\nno flag\nno text\n18446744073709551615\non\n5\n",
    "nested-options": (b"miss divide -> 42\nmiss zero -> 9\nmiss empty -> 5\n"
                       b"miss 0 -> 0\nhit 17\n"),
    "nested-guards": b">?7\n>?12\n>?14\n>?99\n>?0\n>?5\n>?0\n",
    "field-guards": b"14\n21\n3\n42\n1\nempty\n",
    "constants": b"0\n12\n1016\n",
    "constant-guards": (b"18446744073709551615\n9223372036854775808\n"
                        b"9223372036854775807\n3\n1 empty\n3 42\n3 12\n"),
}
BAD = {
    "array index must be u64": "fn f()->result{array_get([1],false)}",
    "expected an array": "fn f()->result{array_get(42,0)}",
    "array index out of bounds": "fn f()->u64{[1][1]}",
    "unknown constant": "fn f(i:u64)->[u64;1]{array_with([1],i,42)}",
    "division by zero": "fn f(x:u64)->u64{7/x}",
    "addition overflow": "fn f(x:u64)->u64{x+1}",
    "argument outside declared range": "fn f()->u64{g(7)} fn g(x:u64[0..=6])->u64{x}",
    "try expects result": "fn f()->result{let x=try 42;ok(x)}",
    "binding type mismatch": "fn f()->unit{let x:u64=false;}",
    "recursive call cycle": "fn f()->u64{g()} fn g()->u64{f()}",
    "effect": "fn f()->unit{print(42)}",
    "unknown field": "record A(v:u64);fn f(a:A)->u64{a.other}",
    "outside declared range": "record A(v:u64[1..=4]);fn f()->A{A(0)}",
    "duplicate": "record A(x:u64,y:u64);fn f()->A{A(x:1,x:2)}",
    "missing": "record A(x:u64,y:u64);fn f()->A{A(y:1)}",
    "unknown": "record A(x:u64,y:u64);fn f()->A{A(z:1,y:2)}",
    "record update base type mismatch":
        "record A(x:u64);record B(x:u64);fn f(b:B)->A{A(x:1,..b)}",
    "record update base must be last": "record A(x:u64);fn f(a:A)->A{A(..a,x:1)}",
    "mixed record arguments": "record A(x:u64,y:u64);fn f(a:A)->A{A(1,..a)}",
    "return type mismatch": "record A(v:bool);record B(v:bool);fn f()->A{B(true)}",
    "result payload type mismatch": "fn f()->result<bool,bytes>{ok(1)}",
    "result argument mismatch":
        "fn accept(x:result<bool,u64>)->unit{}"
        "fn f()->unit{let x:result<bool,bytes>=ok(true);accept(x)}",
    "try error type mismatch":
        "fn f(x:result<slice,bytes>)->result<u64,bool>{let s=try x;ok(slice_len(s))}",
    "missing match arm":
        "enum E{N(u64)}fn f(e:E)->u64{match e{E.N(n) if true{n}}}",
    "duplicate match arm":
        "enum E{N(u64),B(bool)}fn f(e:E)->unit{match e{E.N(n){} E.N(n) if n>0{} E.B(b){}}}",
    "expected bool":
        "enum E{N(u64)}fn f(e:E)->u64{match e{E.N(n) if n{n} E.N(n){0}}}",
    "unknown binding":
        "enum E{N(u64)}fn f(e:E)->unit{match e{E.N(n) if n>0{} E.N(m) if n==0{} E.N(m){}}}",
    "match branches have different types":
        "enum E{N(u64)}fn f(e:E)->u64{match e{E.N(n) if n==0{false} E.N(n){n}}}",
    "possible division by zero":
        "enum E{N(u64)}fn f(e:E)->u64{match e{E.N(n) if n!=0{42/n} E.N(n){42/n}}}",
    "cannot infer option payload": "fn f()->unit{let n=none;}",
    "option argument mismatch":
        "fn take(x:option<u64>)->unit{}fn f()->unit{take(some(false))}",
}
NARROW_GOOD = {
    "narrow": b"16711425\n4311678720\n16843009\n65535\n",
    "signed-widths": b"65535\n-65535\n2147483774\n-2147483776\n-3\n0\n6\n",
}
NARROW_BAD = [
    ("binding outside declared range", "fn f()->unit{let x:u8=256;}"),
    ("argument outside declared range", "fn f()->u16{g(65536)}fn g(x:u16)->u16{x}"),
    ("return outside declared range", "fn f(x:u32)->u32{x+1}"),
    ("outside declared range", "record A(x:u8[1..=255]);fn f(a:A)->A{A(x:0,..a)}"),
    ("integer bound exceeds type", "fn f()->u8[0..=256]{0}"),
    ("integer bound exceeds type", "fn f(x:u16[65536..=65535])->u64{x}"),
    ("integer bound exceeds type", "record A(x:u32[0..=4294967296]);"),
    ("empty integer range", "fn f(x:u8[8..=7])->u64{x}"),
    ("invalid result payload type", "fn f()->result<u8,u64>{ok(0)}"),
    ("invalid result payload type", "fn f()->result<u64,u32>{err(0)}"),
    ("integer bound exceeds type", "const N:u64=255;fn f()->u8[0..=N+1]{0}"),
    ("binding outside declared range", "fn f()->unit{let x:i8=-129;}"),
    ("argument outside declared range", "fn f()->unit{g(32768)}fn g(x:i16)->unit{}"),
    ("return outside declared range", "fn f(x:i32)->i32{-x}"),
    ("return outside declared range", "fn f(x:i16)->i8{if x < -128 {-128} else {x}}"),
    ("integer bound exceeds type", "record R(x:i16[-32769..=0]);"),
    ("empty integer range", "fn f()->i8[-1..=-2]{-1}"),
    ("binding type mismatch", "fn f(x:u32)->unit{let y:i32=x;}"),
    ("invalid option payload type", "fn f()->option<i8>{none}"),
]
# These programs rely on features of the shared Linux and macOS compiler.
SEED_GOOD = {
    "packet": b"255 42\ntruncated at 1\nbad kind 42\n",
    "generics": b"ready\n18446744073709551615\n3\n",
    "readings": b"0\naccepted\nskip 1\n2\naccepted\n2\naccepted\nend\n",
    "callbacks": b"42\n41\n",
}
SEED_BAD = {
    "result payload type mismatch":
        "fn leak(borrow data:slice)->result<slice,bytes>{ok(subslice(data,0,1))}",
    "cannot write through borrowed slice":
        "fn change(borrow data:slice)->result<u64,bytes> needs{native}{"
        "let alias=subslice(data,0,1);let stored=slice_put(alias,0,1);ok(1)}",
    "try error type mismatch":
        "fn load(borrow data:slice)->result<u64,bytes> needs{native}{"
        "let n=try slice_get(data,0);ok(n)}",
    "type argument mismatch":
        "fn first<T>(a:T,b:T)->T{a}fn f()->u64{first(1,false)}",
    "invalid type argument":
        "fn identity<T>(x:T)->T{x}fn f(borrow data:slice)->slice{identity(data)}",
    "unused type parameter": "fn first<T,U>(a:T)->T{a}",
    "loop control outside loop": "fn stop()->unit{break}",
    "cannot infer result payload":
        "fn relay<T,E>(r:result<T,E>)->result<T,E>{r}"
        "fn leak<A,B>(x:A,y:B)->result<A,B>{relay(ok(x))}",
    "recovery handler input type mismatch":
        "record A(n:u64);record B(n:u64);"
        "fn start(n:u64,s:bool)->result<u64,A>{err(A(n))}"
        "fn retry(b:B,s:bool)->result<u64,A>{ok(b.n)}"
        "fn plan()->unit{let p=recover(defer(start,1),retry);}",
    "callback must be pure":
        "fn apply(op:fn(u64)->u64)->u64{op(1)}fn log(n:u64)->u64 needs{stdout}{print(n);n}"
        "fn f()->u64{apply(log)}",
    "callback type mismatch":
        "fn apply(op:fn(u64)->u64)->u64{op(1)}fn flag(n:u64)->bool{n>0}"
        "fn f()->u64{apply(flag)}",
    "callback requires unrestricted parameters":
        "fn apply(op:fn(u64)->u64)->u64{op(1)}fn div(n:u64[1..=9])->u64{42/n}"
        "fn f()->u64{apply(div)}",
}


# The Windows target suite also imports these fixtures and the default
# record_option_rejections() to compare its diagnostics with Linux.
RECORD_OPTION_GOOD = {
    "record-options": (b"0 42 off -3 []\n18446744073709551615 21 on 5 [ok]\n"
                       b"TNB 18446744073709551615 42 - -3 [ok]\n0 42 off -3 []\n- 21 - 5 -\n"),
    "record-option-limits": b"7 9223372036854775808\nsaved\n8 -\n",
}
WIDE_CALL = "record-option-arguments"


def record_option_rejections(*, wasm=False):
    # Keep one boundary violation per case. Record option tags contribute
    # to both the argument and live-slot counts.
    row = ("record R(n:option<u64>,scale:u64[1..=4],active:option<bool>,"
           "offset:i64[-10..=10],label:option<bytes>);")
    copies = "".join(f"let copy{i}=r;" for i in range(7))
    field_range = "argument outside declared range" if wasm else "field outside declared range"
    local_limit = "too many local slots (limit 64)"
    failures = [
        ("invalid option payload type", "record R(x:option<slice>);"),
        ("record field type mismatch", row + "fn f()->R{R(some(false),1,none,-3,none)}"),
        ("record field type mismatch", row + "fn f(r:R)->R{R(label:r.n,..r)}"),
        (field_range, row + "fn f(r:R)->R{R(scale:0,..r)}"),
        ("try expects result", row + "fn f(r:R)->result{let n=try r.n;ok(n)}"),
        ("missing match arm", row + "fn f(r:R)->unit{match r.active{none{}}}"),
        ("too many record words", row.replace(");", ",extra:bool);")),
        ("too many record words", "record R(a:option<u64>,b:option<bool>,c:option<bytes>,"
                                  "d:option<u64>,e:option<bool>);"),
        ("invalid variant payload type", row + "enum Event{Data(R)}"),
        ("invalid result payload type", row + "fn f(input:result<R,bool>)->unit{}"),
        (local_limit, row + "fn f(r:R)->unit{" + copies + "let extra=0;}"),
    ]
    if wasm:
        # Count source parameters separately from the live words they use.
        scalars = ",".join(f"n{i}:u64" for i in range(16))
        rows = ",".join(f"r{i}:R" for i in range(8))
        failures.extend([
            ("too many parameters", row + f"fn f(r:R,{scalars})->unit{{}}"),
            (local_limit, row + f"fn f({rows},extra:bool)->unit{{}}"),
        ])
    else:
        failures.append(("too many argument slots", row + "fn f(a:R,b:R,extra:bool)->unit{}"))
    return failures


def constant_rejections(label):
    # Wasm uses different wording for runtime subtraction and record
    # arguments. All targets agree on subtraction in a constant expression.
    wasm = label.startswith("wasm")
    underflow = "possible subtraction underflow" if wasm else "possible underflow"
    field = "argument outside declared range" if wasm else "field outside declared range"
    row = "const ZERO:u64=0;record A(n:u64,m:u64);fn f(a:A)->u64"
    return [
        ("unknown constant", "const N:u64=M;const M:u64=1;"),
        ("duplicate constant", "const N:u64=1;const N:u64=2;"),
        ("shadowed binding", "const N:u64=1;fn f(N:u64)->u64{N}"),
        ("constant is not callable", "const N:u64=1;fn f()->u64{N()}"),
        ("call in constant expression", "const N:u64=wrap_add(1,2);"),
        ("integer overflow", "const N:u64=18446744073709551616;"),
        ("possible addition overflow", "const N:u64=(18446744073709551615+1)-1;"),
        ("possible multiplication overflow", "const N:u64=4294967296*4294967296*0;"),
        ("possible underflow", "const N:u64=(0-1)+1;"),
        ("possible division by zero", "const N:u64=1/(2-2);"),
        ("possible division by zero", "const N:u64=5;fn f()->u64[0..=7%(N-5)]{0}"),
        ("constant outside declared range", "const N:u64=1;const M:u64[N..=N+2]=0;"),
        ("constant outside declared range", "const N:u64=1;const M:u64[N..=N+2]=4;"),
        ("empty integer range", "const N:u64=1;const M:u64[N..=N-1]=1;"),
        ("binding outside declared range", "const N:u64=2;fn f()->unit{let x:u64[N..=N+1]=1;}"),
        (underflow, "const N:u64=2;fn f()->u64{N-3}"),
        # The proof applies to exactly one field of one immutable binding.
        (underflow, "record A(n:u64);fn f(a:A,b:A)->u64{if a.n>0{b.n-1}else{0}}"),
        (field, "record A(n:u64[0..=3]);fn f(a:A)->A{if a.n<=3{A(n:a.n+1,..a)}else{a}}"),
        (field, "const N:u64=3;record A(n:u64[0..=N]);"
                "fn f(a:A)->A{if N>=a.n{A(n:a.n+1,..a)}else{a}}"),
        ("possible division by zero", "record A(n:u64);fn f(a:A)->unit{if a.n>0{let x=1/A(n:0,..a).n;}}"),
        ("possible division by zero", row + "{if ZERO<a.n{1/a.m}else{0}}"),
        ("possible division by zero", row + "{if ZERO==a.n{1/a.n}else{0}}"),
        ("possible division by zero", row + "{if ZERO<a.n{let x=1/a.n;};1/a.n}"),
        ("possible division by zero", row + "{if a.n+ZERO>ZERO{1/a.n}else{0}}"),
        ("possible division by zero", "const N:u64=0;record A(n:u64);enum E{One(A)}"
                                      "fn f(e:E)->u64{match e{E.One(a) if a.n>N{1/a.n} E.One(a){1/a.n}}}"),
    ]


def match_rejections(label):
    # A nested arm may reuse a sibling's name, but no active binding.
    shadow = "shadowed binding"
    if label.startswith("wasm"):
        shadow = "duplicate binding"
    elif label == "windows-x64":
        shadow = "duplicate or shadowed local"
    pair = "fn f(a:option<u64>,b:option<u64>)->"
    guard = ("enum E{N(u64)}fn wrap(e:E)->E{e}"
             "fn f(e:E)->u64{match (wrap(e)){E.N(n) if match (wrap(e))")
    return [
        ("missing match arm", "fn f(x:option<u64>)->unit{match x{some(n){}}}"),
        ("missing match arm", pair + "unit{match a{none{match b{none{}some(n){}}}}}"),
        ("duplicate match arm", pair + "u64{match a{none{match b{none{0}some(n){n}}}none{1}}}"),
        ("none takes no payload", pair + "unit{match a{none{match b{none(v){}some(n){}}}some(i){}}}"),
        ("unknown binding", pair + "unit{match a{none{match b{none{}some(n){}}}some(i){let y=1/n;}}}"),
        (shadow, pair + "unit{match a{none{match b{some(a){}none{}}}some(n){}}}"),
        (shadow, "enum E{N(u64),B(bool)}fn f(a:option<u64>,b:option<u64>,k:E)->u64{"
                 "match a{none{match b{none{match k{E.N(n){n}E.B(b){0}}}some(n){n}}}some(n){n}}}"),
        (shadow, guard + "{E.N(n){n>0}}{n}E.N(n){0}}}"),
        ("expected bool", guard + "{E.N(m){m}}{n}E.N(n){0}}}"),
        # A nonzero test of another payload cannot narrow n. A present
        # payload and a merged result can each still be zero.
        ("possible division by zero", guard + "{E.N(m){m>0}}{84/n}E.N(n){0}}}"),
        ("possible division by zero",
         pair + "u64{match a{none{match b{none{1}some(n){84/n}}}some(n){n}}}"),
        ("possible division by zero",
         pair + "u64{let n=match a{none{match b{none{1}some(x){0}}}some(v){1}};84/n}"),
    ]


def cases(label, wide=True, narrow=True):
    seed = label.startswith(("linux-", "macos-"))
    programs = {name: expected for name, expected in GOOD.items() if wide or name != "wide"}
    # A diagnostic can be expected by multiple independent cases.
    failures = list(BAD.items())
    failures.extend([
        ("cannot infer option payload", "record Box<T>(item:option<T>);fn f()->unit{let x=Box(none);}"),
        ("invalid option payload type", "record Box<T>(item:option<T>);fn f(x:Box<slice>)->unit{}"),
        ("record update base type mismatch",
         "record Box<T>(item:option<T>);fn f(x:Box<bool>)->unit{let y=Box(item:some(4),..x);}"),
        ("array replacement type mismatch", "fn f()->unit{let a=array_set([0],0,true);}"),
        ("array index must be u64", "fn f()->unit{let a=array_set([1],false,2);}"),
        ("array_set result supports at most 7 elements", "fn f()->unit{let a=array_set([1,2,3,4,5,6,7,8],0,1);}"),
        ("invalid result payload type", "fn f()->result<[u64;8],u64>{err(0)}"),
        ("invalid result payload type", "fn f()->result<u64,[u64;1]>{ok(1)}"),
        ("possible i64 overflow", "fn f(x:i64)->i64{x+1}"),
        ("possible i64 overflow", "fn f(x:i64)->i64{x-1}"),
        ("possible i64 overflow", "fn f(x:i64)->i64{-x}"),
        ("possible i64 overflow", "fn f(x:i64)->i64{x*2}"),
        ("possible i64 overflow", "fn f(x:i64)->i64{x / -1}"),
        ("possible i64 overflow", "fn f(x:i64)->i64{x % -1}"),
        ("possible division by zero", "fn f(d:i64[-1..=1])->i64{90/d}"),
        ("possible division by zero", "fn f(d:i64[-1..=1])->i64{90%d}"),
        ("duplicate wildcard arm", "enum E{A(u64)}fn f(v:E)->i64{match v{_{-2} _{-1}}}"),
        ("unreachable wildcard arm", "enum E{A(u64)}fn f(v:E)->i64{match v{E.A(n){-2} _{-1}}}"),
        ("wildcard arm cannot have a guard", "enum E{A(bool)}fn f(v:E)->i64{match v{_ if true{-1}}}"),
        ("wildcard arm must be last", "enum E{A(u64)}fn f(v:E)->i64{match v{_{-2} E.A(n){-1}}}"),
    ])
    failures.extend(match_rejections(label))
    failures.extend(constant_rejections(label))
    if narrow:
        programs.update(NARROW_GOOD)
        failures.extend(NARROW_BAD)
    if seed:
        programs.update(SEED_GOOD)
        failures.extend(SEED_BAD.items())
        if narrow:
            failures.append(("invalid variant payload type", "enum Event{Value(u16)}"))
    programs.update(RECORD_OPTION_GOOD)
    wasm = label.startswith("wasm")
    failures.extend(record_option_rejections(wasm=wasm))
    if wasm:
        programs[WIDE_CALL] = b"18446744073709551615 42 off -3 -\n- 21 - 5 right\n"
    return programs, failures


def constant_limits(folder):
    # Hit the last declaration and expression slots together. Cross each
    # limit separately so one rejection cannot mask the other.
    chain = "const C0:u64=1;\n" + "".join(
        f"const C{i}:u64=C{i-1}+1;\n" for i in range(1, 2048))

    def read(value, depth):
        bound = "(" * depth + value + ")" * depth
        return f"fn read(n:u64[0..={bound}])->u64{{n}}"

    def entry(value):
        return f"fn main()->unit needs{{stdout}}{{print(read({value}))}}"

    named = folder / "constant-limits.oil"
    plain = folder / "literal-control.oil"
    named.write_text(chain + read("C2047", 512) + entry("C2047"))
    plain.write_text(read("2048", 0) + entry("2048"))
    return named, plain, [
        ("too many constants", chain + "const C2048:u64=C2047+1;" + read("C2047", 512)),
        ("constant expression nesting limit", chain + read("C2047", 513)),
    ]


def exercise(tmp, label, builder, runner, *, wide=True, narrow=True, env=None, suffix=(),
             harness=None):
    def invoke(command, *, timeout=30, environment=None):
        if harness is not None:
            return harness(command)
        return subprocess.run(command, env=environment, input=b"", capture_output=True,
                              timeout=timeout)

    def build(source):
        image = folder / (source.stem + (".exe" if label == "windows-x64" else ""))
        built = invoke([*builder, source, "-o", image, *suffix])
        if built.returncode:
            raise RuntimeError(f"{label} failed to build {source.name}: {built}")
        if not image.stat().st_size:
            raise ValueError(f"{label} produced an empty {source.name} image")
        return image

    folder = tmp / label
    folder.mkdir()
    programs, failures = cases(label, wide, narrow)
    sources = [(HERE / f"{name}.oil", expected) for name, expected in programs.items()]
    named, plain, beyond_limits = constant_limits(folder)
    sources.append((named, b"2048\n"))
    failures.extend(beyond_limits)
    for source, expected in sources:
        image = build(source)
        if source == named and image.read_bytes() != build(plain).read_bytes():
            raise RuntimeError(f"{label} constant limits image differs from literal control")
        if runner is not None:
            result = invoke([*runner, image], environment=env, timeout=60)
            if result.returncode or result.stdout != expected:
                raise RuntimeError(f"{label} {source.name} expected {expected!r}, got {result}")

    def reject(path, reason, *, exact):
        dest = folder / "invalid"
        result = invoke([*builder, path, "-o", dest, *suffix])
        # PE prints file:line:column: message at byte N. The other
        # compilers print message N. Keep older fragment checks intact.
        message = result.stderr.rpartition(b" ")[0]
        if label == "windows-x64":
            message = message.rpartition(b": ")[2].removesuffix(b" at byte")
        matches = message == reason.encode() if exact else reason.encode() in result.stderr
        if result.returncode != 2 or result.stdout or not matches or dest.exists():
            raise RuntimeError(f"{label} should reject {path.read_text()[-240:]} for {reason}, got {result}")

    exact = set(record_option_rejections(wasm=label.startswith("wasm")))
    for i, (reason, source) in enumerate(failures):
        bad = folder / f"bad{i}.oil"
        bad.write_text(source + " fn main()->unit{}")
        reject(bad, reason, exact=(reason, source) in exact)
    rejected = len(failures)
    if WIDE_CALL not in programs:
        # Check the identical call site as well as the isolated signature.
        reject(HERE / f"{WIDE_CALL}.oil", "too many argument slots", exact=True)
        rejected += 1
    outcome = "executed" if runner is not None else "built (SKIP execution, no runner)"
    print(f"{label}: {len(sources)} {outcome}, {rejected} rejected", flush=True)


def macos_on_linux(tmp, runner, narrow):
    target = ROOT / "targets/macos"
    if runner is None:
        # Keep the builder and diagnostic checks even without an ARM64 CPU.
        cross = tmp / "macos-cross"
        subprocess.run([target / "rebuild.sh", cross], check=True, timeout=60)
        exercise(tmp, "macos-arm64-cross", [cross / "oil-cross", "build"], None,
                 narrow=narrow)
        return

    # Run both the checked-in Mach-O seed and its outputs. The existing
    # harness checks signatures, relocates code and adapts Darwin syscalls.
    sys.path.insert(0, str(target))
    try:
        from verify_shared import execute
    finally:
        sys.path.pop(0)

    def run_macho(command):
        return execute(tmp, runner, command[0].read_bytes(), args=command[1:])

    exercise(tmp, "macos-arm64-linux-harness", [ROOT / "seeds/oil-macos-arm64", "build"],
             [], narrow=narrow, harness=run_macho)


def linux(tmp, wide, narrow=True):
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    other, emulator = ("arm64", "aarch64") if host == "x64" else ("x64", "x86_64")
    seed = ROOT / "seeds" / f"oil-linux-{host}"
    exercise(tmp, f"linux-{host}", [seed, "build"], [], narrow=narrow)
    qemu = os.getenv(f"QEMU_{emulator.upper()}") or shutil.which(f"qemu-{emulator}")
    if qemu:
        other_seed = ROOT / "seeds" / f"oil-linux-{other}"
        exercise(tmp, f"linux-{other}", [qemu, other_seed, "build"], [qemu], narrow=narrow)
    else:
        exercise(tmp, f"linux-{other}", [seed, "build"], None, narrow=narrow,
                 suffix=["--target", f"linux-{other}"])

    macos_on_linux(tmp, [] if host == "arm64" else ([qemu] if qemu else None), narrow)

    def generator(name, files):
        sources = [ROOT / "targets" / name / f"{file}.oil" for file in files.split()]
        binary = tmp / f"oil-{name}"
        subprocess.run([seed, "build", *sources, "-o", binary], check=True, timeout=30)
        return binary

    wasm = generator("wasm", "source binary compile")
    node = ["node", HERE / "run.mjs"] if shutil.which("node") else None
    exercise(tmp, "wasm", [wasm], node, wide=wide, narrow=narrow)
    exercise(tmp, "wasm-runtime", [wasm, "--runtime"], node, wide=wide, narrow=narrow)

    windows = generator("windows", "source expressions statements pe x64 main")
    wine = os.getenv("WINE") or shutil.which("wine")
    env = dict(os.environ, WINEPREFIX=str(tmp / "wine"), WINEDEBUG="-all",
               WINEDLLOVERRIDES="winemenubuilder.exe=d")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    try:
        exercise(tmp, "windows-x64", [windows, "build"], [wine] if wine else None,
                 wide=wide, narrow=narrow, env=env)
    finally:
        if wine and shutil.which(wine):
            server = Path(shutil.which(wine)).with_name("wineserver")
            if server.exists():
                subprocess.run([server, "-w"], env=env, check=True, timeout=30)


def remote_mac(host, narrow=True):
    if not host or host.startswith("-"):
        raise ValueError("Expected an SSH host or alias")
    programs, _ = cases("macos-arm64", narrow=narrow)
    files = ["seeds/oil-macos-arm64", "tests/portable/verify.py",
             f"tests/portable/{WIDE_CALL}.oil",
             *(f"tests/portable/{name}.oil" for name in programs)]
    bundle = subprocess.check_output(["tar", "-C", ROOT, "-czf", "-", *files])
    subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=10", host, f"""
        set -eu
        test "$(uname -sm)" = "Darwin arm64"
        work=$(mktemp -d)
        cleanup() {{ rm -rf "$work"; }}
        trap cleanup EXIT
        tar -xzf - -C "$work"
        python3 -IB "$work/tests/portable/verify.py" {"--narrow" if narrow else "--no-narrow"}
    """], input=bundle, check=True, timeout=180)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mac", metavar="HOST", help="also build and run on this Apple silicon Mac")
    parser.add_argument("--wide", action=argparse.BooleanOptionalAction, default=True,
                        help="require full-width results on Wasm and PE (default)")
    parser.add_argument("--narrow", action=argparse.BooleanOptionalAction, default=True,
                        help="check signed and unsigned 8-, 16- and 32-bit annotations (default)")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        if platform.system() == "Linux":
            linux(Path(folder), args.wide, args.narrow)
            if args.mac:
                remote_mac(args.mac, args.narrow)
        elif platform.system() == "Darwin" and platform.machine() == "arm64":
            exercise(Path(folder), "macos-arm64", [ROOT / "seeds/oil-macos-arm64", "build"], [],
                     narrow=args.narrow)
        else:
            parser.error("Run from Linux x64, Linux ARM64 or macOS ARM64")
