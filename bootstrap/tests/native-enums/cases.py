"""Generate native enum layout checks and source-anchored rejections."""
from itertools import product
from pathlib import Path

from generics.verify import sample

HERE = Path(__file__).resolve().parent
ITEM = "enum E<T>{A(T),B,Other(bytes)}"
WIDE = "record R(x:[u64;7]);"


def matrix(generic, start, end):
    # Permute payloads independently of argument order. The first group
    # fills the nominal table with one template and 255 concrete instances.
    variants = ("First", "Second", "Third", "Fourth")
    order = (3, 1, 0, 2)
    types = ("u64", "bool", "bytes", "slice")
    declarations = []
    if generic:
        declarations.append("enum Quad<A,B,C,D>{First(D),Second(B),Third(A),Fourth(C),Empty}")
    functions, calls, output = [], [], []
    for row, kinds in enumerate(product(range(4), repeat=4)):
        if not start <= row < end:
            continue
        names = [types[k] for k in kinds]
        if generic:
            ctor = "Quad"
            ty = f"Quad<{','.join(names)}>"
        else:
            ctor = ty = f"Quad{row}"
            fields = [f"{tag}({names[i]})" for tag, i in zip(variants, order)]
            declarations.append(f"enum {ctor}{{{','.join(fields)},Empty}}")
        arms = []
        for tag, i in zip(variants, order):
            expression, text = sample(kinds[i], row, i)
            show = ("v", 'if v{"yes"}else{"no"}', "v", "slice_len(v)")[kinds[i]]
            arms.append(f"{ctor}.{tag}(v){{print({show})}}")
            calls.append(f"show{row}({ctor}.{tag}({expression}));")
            output.append(text)
        arms.append(f'{ctor}.Empty{{print("-")}}')
        functions.append(f"fn show{row}(x:{ty})->unit needs{{stdout}}{{match x{{{''.join(arms)}}}}}")
        calls.append(f"show{row}({ty}::Empty);")
        output.append("-")
    program = [*declarations, *functions, "fn main()->unit needs{stdout}{", *calls, "}"]
    return "\n".join(program), ("\n".join(output) + "\n").encode()


def full_table():
    # The last argument uses a 9-bit record ID in the high position.
    # The instance has ID 511 and must survive a result round trip.
    return "".join(f"record Pad{i}(x:u64);" for i in range(253)) + """
record Last(high:u64);
enum Pick<A,B,C,D>{Top(D),One(A),Two(B),Three(C)}
fn get()->result<Pick<u64,bytes,bool,Last>,u64>{ok(Pick.Top(Last(42)))}
fn main()->unit needs{stdout}{
    match get(){
        ok(item){match item{Pick<u64,bytes,bool,Last>.Top(r){print(r.high)} _{print(0)}}}
        err(n){print(n)}
    }
}
"""


def negatives():
    # @ identifies the first rejected byte of the original source.
    yield "duplicate", "enum E<T,@T>{A(T)}", "duplicate type parameter"
    yield "shadow", "enum E<@T>{A(T)}record T(x:u64);", "invalid type parameter"
    yield "too-many", "enum E<A,B,C,D,@F>{X(A),Y(B),Z(C),V(D),W(F)}", "too many type parameters"
    yield "unused", "enum E<@T>{A(bool),B}", "unused enum type parameter"
    yield "empty", "enum E<T>{@}", "empty enum"
    yield "variant", "enum E<T>{A(T),@A(bool)}", "duplicate variant"
    yield "variant-count", "enum E<T>{A(T),B,C,D,F,G,H,I,@J}", "too many variants"
    yield "one-payload", "enum E<T>{A(T@,T)}", "expected one variant payload type"
    yield "empty-type", "enum E<T>{A(@)}", "expected one variant payload type"
    yield "duplicate-enum", ITEM + "record @E(x:u64);", "duplicate enum name"
    yield "fixed-type", "enum E<T>{A(T),B(@R)}record R(x:u64);", "unknown type"
    yield "recursive", "enum E<T>{A(T),B(@E)}", "invalid variant payload type"
    yield "bare", ITEM + "fn f(x:@E)->unit{}", "expected enum type arguments"
    yield "bare-result", ITEM + "fn f()->result<@E,u64>{err(0)}", "expected enum type arguments"
    for i, args in enumerate(("@>", "u64@,>", "u64@,bool>")):
        yield f"count{i}", ITEM + f"fn f(x:E<{args})->unit{{}}", "wrong enum type argument count"
    for i, ty in enumerate(("i64", "u8", "u64[1..=4]", "unit", "E<u64>", "[u64;1]", "option<bool>")):
        yield f"invalid{i}", ITEM + f"fn f(x:E<@{ty}>)->unit{{}}", "invalid enum type argument"
    yield "abstract", ITEM + "fn f<R>(x:R)->E<@R>{E.A(x)}", "invalid enum type argument"
    yield "generic-record", "record R<T>(x:T);" + ITEM + "fn f(x:E<@R<bool>>)->unit{}", "invalid enum type argument"
    yield "wide", "record R(x:[u64;8]);" + ITEM + "fn f(x:E<@R>)->unit{}", "invalid variant payload type"
    yield "wide-ok", WIDE + ITEM + "fn f(x:result<@E<R>,u64>)->unit{}", "invalid result payload type"
    yield "wide-err", WIDE + ITEM + "fn f(x:result<u64,@E<R>>)->unit{}", "invalid result payload type"
    yield "unknown", ITEM + "fn f()->E<bool>{E.@Value(1)}", "unknown variant"
    yield "mismatch", ITEM + "fn f()->E<bool>{E.A(@7)}", "variant payload type mismatch"
    yield "wrong-instance", ITEM + "fn f()->E<bool>{@E<u64>.A(7)}", "wrong enum instance"
    yield "tag-arg", ITEM + "fn f()->E<bool>{E.B@(true)}", "variant takes no payload"
    yield "tag-parens", ITEM + "fn f()->E<bool>{E.B@()}", "variant takes no payload"
    yield "excess", ITEM + "fn f()->E<bool>{E.A(true,@7)}", "expected one variant payload"
    yield "missing", ITEM + "fn f()->E<bool>{E.A(@)}", "expected one variant payload"
    yield "unqualified", ITEM + "fn f()->unit{let x=E<bool>@(true);}", "expected qualified variant"
    yield "partial", "enum E<A,B>{X(A),Y(B)}fn f()->unit{let e=@E.X(7);}", "cannot infer enum type arguments"
    for i, tag in enumerate(("B", 'Other("bad")')):
        yield f"infer{i}", ITEM + f"fn f()->unit{{let x=@E.{tag};}}", "cannot infer enum type arguments"
    subject = ITEM + "fn f(x:E<bool>)->bool{match x{"
    yield "arm", subject + "E.A(a){a}@}}", "missing match arm"
    yield "pattern", subject + "@E<u64>.A(a){true} _{false}}}", "wrong enum instance"
    yield "tag-binding", subject + "E.B@(v){true} _{false}}}", "variant takes no payload"
    yield "guard", subject + "E.B if 1 @{true} _{false}}}", "expected bool"
    yield "exhaustive", subject + "E.B if true {true} E.A(a){a} E.Other(msg){false}@}}", "missing match arm"
    yield "binding", subject + "E.A@{true} _{false}}}", "expected one variant binding"
    yield "already", subject + "E.B{true} @E.B{true} _{false}}}", "duplicate match arm"
    yield "borrow", ITEM + "fn f(borrow view:slice)->E<slice>{E.A(@view)}", "variant payload type mismatch"
    yield "infer-borrow", ITEM + "fn f(borrow v:slice)->unit{let x=E.A(@v);}", "invalid enum type argument"
    yield "infer-enum", ITEM + "fn f()->unit{let x=E.A(@E.A(true));}", "invalid enum type argument"
    yield "call", ITEM + "fn f(x:E<u64>)->unit{}fn g()->unit{let x:E<bool>=E.B;@f(x)}", "record argument mismatch"
    yield "try", ITEM + "fn f(x:result<E<u64>,E<bool>>)->result<E<u64>,E<bytes>>{let y=@try x;ok(y)}", "try error type mismatch"
    yield "discard", ITEM + "fn f()->unit{let @r:result<E<u64>,E<bytes>>=ok(E.B);}", "discarded result"
    window = (HERE / "pass/slices.oil").read_text().replace("packed_set(18,", "@packed_set(17,")
    yield "overlap", window, "write overlaps borrowed slice"
    full = full_table().replace("fn main()", "fn extra(x:@Pick<u64,bool,bytes,Last>)->unit{}fn main()")
    yield "limit", full, "too many nominal types (limit 256)"
