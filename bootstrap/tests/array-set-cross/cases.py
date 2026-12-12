"""Common programs and deterministic expectations for checked updates."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX = 2**64 - 1
ROW = "[u64;7]"
RESULT = f"result<{ROW},u64>"


def matrix():
    """Observe all words, including both aliases after a hit or a miss."""
    definitions, calls, lines = [], [], []
    for n in range(1, 8):
        row = [2**63 + n * 100 + i for i in range(n)]
        ty = f"[u64;{n}]"
        dump = "".join(f'write(a[{i}]);write(" ");' for i in range(n - 1))
        definitions.append(f"""
fn dump{n}(a:{ty})->unit needs{{stdout}}{{{dump}print(a[{n - 1}])}}
fn relay{n}(r:result<{ty},u64>)->result<{ty},u64>{{r}}
fn check{n}(a:{ty},i:u64,v:u64)->unit needs{{stdout}}{{
    let alias=a;
    let r:result<{ty},u64>=array_set(alias,i,v,);
    match relay{n}(r){{
        ok(copy){{write("ok ");dump{n}(copy)}}
        err(e){{write("err ");print(e)}}
    }};
    dump{n}(a);
    dump{n}(alias)
}}""")
        # A high index can look valid after truncating or scaling it.
        misses = (2**32, 2**61, 2**63 + n - 1, MAX)
        calls.append(f"let row{n}={row};")
        calls.append(f"for i in range({n + 1}){{check{n}(row{n},i,wrap_sub({MAX},i))}};")
        calls.append(f"check{n}(row{n},{n - 1},0);")
        calls.extend(f"check{n}(row{n},{i},42);" for i in misses)
        attempts = [(i, MAX - i) for i in range(n + 1)] + [(n - 1, 0)]
        for i, v in attempts + [(index, 42) for index in misses]:
            if i < n:
                changed = row.copy()
                changed[i] = v
                lines.append("ok " + " ".join(map(str, changed)))
            else:
                lines.append(f"err {i}")
            lines.extend([" ".join(map(str, row))] * 2)
    main = "fn main()->unit needs{stdout}{\n" + "\n".join(calls) + "\n}"
    return "\n".join([*definitions, main]), ("\n".join(lines) + "\n").encode()


def full(extra=""):
    # At the last call, 17 parameter slots + five 8-slot results + 7 array
    # words are live. Both signatures have 16 argument words excluding tags.
    return f"""
fn show(r:{RESULT})->unit needs{{stdout}}{{
    match r{{ok(a){{write("ok ");print(a[6])}}err(e){{write("err ");print(e)}}}}
}}
fn pair(a:{RESULT},b:{RESULT},c:[u64;2])->unit needs{{stdout}}{{
    show(a);show(b);print(c[0]);print(c[1])
}}
fn full(r:{RESULT},a:{ROW},c:[u64;2])->unit needs{{stdout}}{{
    let r1=r;let r2=r1;let r3=r2;let r4=r3;let r5=r4;let copy=a;
    {extra}
    pair(r5,array_set(copy,c[0],c[1]),c)
}}"""


def shared():
    yield "matrix", *matrix()
    for stem in ("order", "flow"):
        yield stem, (HERE / f"{stem}.oil").read_text(), (HERE / f"{stem}.out").read_bytes()
    yield "full", full() + f"""
fn main()->unit needs{{stdout}}{{
    let a=[0,1,2,3,4,5,6];
    full(array_set(a,6,42),a,[{MAX},99]);
    full(array_set(a,{MAX},0),a,[6,{MAX}])
}}""", f"ok 42\nerr {MAX}\n{MAX}\n99\nerr {MAX}\nok {MAX}\n6\n{MAX}\n".encode()
    # Repeatedly take both edges. Leaking a stack word per hit or miss
    # will exhaust an ordinary stack. The inner range fits standalone Wasm.
    yield "loop", """
fn main()->unit needs{stdout}{
    let total=fold j in range(40) with start=0{
        fold i in range(65536) with sum=start{
            match array_set([1,2,3,4,5,6,7],i%16,10){
                ok(a){wrap_add(sum,a[6])}
                err(e){wrap_add(sum,e)}
            }
        }
    };
    print(total)
}""", f"{40 * 4096 * (6 * 7 + 10 + sum(range(7, 16)))}\n".encode()


def direct(native):
    # oarray reserves the operation name. Visible helpers must win even
    # for exactly the builtin signature and a statically invalid index.
    helper = "fn array_set(a:[u64;1],i:u64,v:u64)->result<[u64;1],u64>{ok([wrap_add(a[0],v)])}"
    main = """fn main()->unit needs{stdout}{
        let array_set=[40];
        match array_set(array_set,1,2){ok(a){print(a[0])}err(e){print(e)}}
    }"""
    yield "prior", helper + main, b"42\n"
    yield "forward", main + helper, b"42\n"
    yield "private", main + "private " + helper, b"42\n"
    yield "hidden", """
fn main()->unit needs{stdout}{
    let array_set=[40];
    match array_set(array_set,other(),42){ok(a){print(a[0])}err(e){print(e)}}
}""", b"42\n"
    if native:
        yield "callback", """
fn apply(array_set:fn(u64)->u64)->u64{array_set(41)}
fn inc(n:u64)->u64{wrap_add(n,1)}
fn main()->unit needs{stdout}{
    match array_set([10],0,apply(inc)){ok(a){print(a[0])}err(e){print(e)}}
}""", b"42\n"
    yield "jumps", """
fn main()->unit needs{stdout}{
    for i in range(4){
        match array_set(if i==0{continue;[0]}else{if i==3{break;[0]}else{[i]}},0,42){
            ok(a){print(a[0])}err(e){print(e)}
        }
    }
}""", b"42\n42\n"


def operation_errors():
    # These diagnostics and byte positions also apply to oarray. The tool
    # accepts more element types, so exclude valid uses of its extensions.
    width = "array_set result supports at most 7 elements"
    for name, args, message in [
        ("empty", "@)", "expected an array argument"),
        ("no-index", "[1]@)", "expected array index argument"),
        ("index-comma", "[1],@)", "expected expression"),
        ("no-value", "[1],0@)", "expected replacement element"),
        ("value-comma", "[1],0,@)", "expected expression"),
        ("fourth", "[1],0,2,@3)", "expected ) after array operation"),
        ("eight", "@[1,2,3,4,5,6,7,8],0,1)", width),
    ]:
        yield name, f"fn f()->unit{{let r=array_set({args};}}", message
    yield "eight-bound", "fn f(a:[u64;8])->unit{let r=array_set(@a,8,0);}", width
    for name, value in [
        ("bool", "false"), ("signed", "-1"), ("bytes", '"s"'), ("record", "R(1)"),
        ("result", "ok(1)"), ("option", "some(1)"),
    ]:
        prefix = "record R(n:u64);fn f()->unit{let r=array_set("
        yield "base-" + name, prefix + f"@{value},0,1);}}", "expected an array"
        yield "index-" + name, prefix + f"[0],@{value},1);}}", "array index must be u64"
        yield "value-" + name, prefix + f"[0],1,@{value});}}", "array replacement type mismatch"
    yield "scalar", "fn f()->unit{let r=array_set(@0,0,1);}", "expected an array"
    yield "array-index", "fn f()->unit{let r=array_set([0],@[1],1);}", "array index must be u64"
    yield "array-value", "fn f()->unit{let r=array_set([0],0,@[1]);}", "array replacement type mismatch"


DROP = "discarded result (use it on every path or bind with let _discard_REASON)"


def rejections(target):
    yield from operation_errors()
    native, pe, wasm = target == "linux", target == "pe", target == "wasm"
    # PE parses both payloads before checking whether their pair is legal.
    # A malformed error type is diagnosed there, ahead of the array success.
    for name, pair in [
        ("eight-payload", "@[u64;4+4],u64"), ("error-array", "u64,@[u64;1]"),
        ("two-arrays", "[u64;1],@[u64;1]" if pe else "@[u64;1],[u64;1]"),
        ("narrow-error", "[u64;2],@u8" if pe else "@[u64;2],u8"),
        ("other-error", "@[u64;2],bool"), ("ranged-error", "[u64;1],@u64[0..=9]"),
        ("nested-result", "@result<[u64;1],u64>,u64"),
    ]:
        yield name, f"fn f(x:result<{pair}>)->unit{{}}", "invalid result payload type"
    yield "option", "fn f(a:option<@[u64;1]>)->unit{}", "invalid option payload type"
    yield "variant", "enum E{Row(@[u64;1])}", "invalid variant payload type"
    for kind in ("u8", "i64", "bool"):
        yield kind, f"fn f(r:result<[@{kind};1],u64>)->unit{{}}", "array element type must be u64"
    for n in range(1, 8):
        wrong = 1 if n == 7 else n + 1
        yield (f"width-{n}", f"fn f(a:[u64;{n}])->unit{{"
               f"let r:result<[u64;{wrong}],u64>=array_set(a,0,1)@;}}", "binding type mismatch")
    for name, op, value in [("scalar-ok", "ok", "0"), ("wide-ok", "ok", "[1,2]"), ("array-err", "err", "[1]")]:
        ctor = f"@{op}({value})" if wasm else f"{op}(@{value})"
        yield name, f"fn f()->result<[u64;1],u64>{{{ctor}}}", "result payload type mismatch"
    for name, ty in [("length", "result<[u64;2],u64>"), ("scalar", "result"), ("record", "result<R,u64>")]:
        call = "take(array_set([1],0,2))"
        at = call.index("array_set") if wasm else len(call) - 1 if pe else 0
        yield (f"call-{name}", f"record R(n:u64);fn take(r:{ty})->unit{{match r{{ok(x){{}}err(e){{}}}}}}"
               f"fn f()->unit{{{call[:at]}@{call[at:]}}}", "result argument mismatch")
    name = "f" if wasm else "@f"
    end = "}@" if wasm else "}"
    yield ("return", f"fn {name}()->result<[u64;2],u64>{{array_set([1],0,0)" + end,
           "function return type mismatch" if pe else "return type mismatch")
    yield ("branch", "fn f()->unit{let r=if true{array_set([1],0,0)}else{array_set([1,2],1,2)}@;}",
           "branches have different types")
    yield ("fold", "fn f()->unit{let r=fold i in range(2) with a=array_set([1],0,0){array_set([1,2],i,2)}@;}",
           "fold type changed")
    yield ("try", "fn f()->result<u64,bool>{let a=@try array_set([0],0,1);ok(a[0])}", "try error type mismatch")
    yield "subscript", "fn f()->u64{array_set([0],0,1)@[0]}", "expected an array"
    yield ("assign", "fn f()->unit{match array_set([0],0,1){ok(a){a[0]@=2;}err(e){}}}", "arrays are immutable")
    yield ("divide", "fn f()->result{let a=try array_set([1],0,2);ok(42@/a[0])}", "possible division by zero")
    yield ("overflow", "fn f(v:u64)->unit{let r=array_set([1],1,v@+1);}", "possible addition overflow")
    yield ("argument-limit", f"fn f(a:{RESULT},b:{RESULT},c:[u64;3])->unit@{{}}", "too many argument slots")
    yield ("result-limit", f"fn f(a:{RESULT},b:{RESULT},c:result<[u64;3],u64>)->unit@{{}}",
           "too many argument slots")
    yield "local-limit", full("let @extra=0;"), "too many local slots (limit 64)"
    yield ("shadow", "fn f()->unit{let x=@array_set([0],0,1);}fn array_set(n:u64)->u64{n}",
           "array argument mismatch")
    for jump in ("break", "continue"):
        operand = f"if i==0{{@{jump};0}}else{{1}}"
        for arg, args in [("index", operand + ",1"), ("value", "0," + operand)]:
            yield (f"{jump}-{arg}", "fn f()->unit{for i in range(2){let r=array_set([0]," + args + ");}}",
                   "loop control with pending operands")
    effect = "cell(0)@" if pe else "@cell(0)"
    for arg, args in [("row", f"[{effect}],0,1"), ("index", f"[1],{effect},1"), ("value", f"[1],1,{effect}")]:
        yield (f"effect-{arg}", f"fn f()->unit{{let r=array_set({args});}}",
               "workspace requires native" if pe else "missing effect")
    if native:
        yield "discard", "fn f()->unit{@array_set([1],0,2);}", DROP
        yield "unused", "fn f()->unit{let @r=array_set([1],1,2);}", DROP
        yield "export-in", "export fn f(a:result<[u64;1],u64>@)->unit{}", "export requires scalar parameters"
        yield "export-out", "export fn f()->result<[u64;1],u64>@{ok([1])}", "export requires scalar return"
    elif pe:
        yield "discard", "fn f()->unit{array_set([1],0,2)@;}", "unused value"
    if wasm:
        yield "discard", "fn f()->unit{array_set([1],0,2);@}", "unused expression"
        message = "cannot export typed result: host ABI requires result<u64, u64>"
        yield "export-in", "export fn f(a:@result<[u64;1],u64>)->unit{}", message
        yield "export-out", "export fn f()->@result<[u64;1],u64>{ok([1])}", message
