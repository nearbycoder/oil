"""Run lowered Oil on the seeds and compare shared programs with native builds."""
import itertools
import operator
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = HERE / "../../seeds"
FLAGS = ["--strict-borrows", "--must-use"]
sys.path.insert(0, str(HERE / "../../tests/targets"))
from check_elf import check_elf


MAX = 2**64 - 1
MIN_I64, MAX_I64 = -(2**63), 2**63 - 1
SIGNED = (HERE / "signed.oil").read_bytes()
FRAME = (HERE / "frame.oil").read_bytes()
OPTIONS = (HERE / "options.oil").read_bytes()
RECORDS = (HERE / "records.oil").read_bytes()
BAD_ELEMENT = "array elements must be u64, i64, bool, a scalar option or a nongeneric record"
BAD_TYPE = "array element type must be u64, i64, bool, a scalar option or a nongeneric record"
TMP = Path(sys.argv[1])
HOST, OTHER, EMULATOR = sys.argv[2:]
RUNNERS = {HOST: []}
if EMULATOR:
    RUNNERS[OTHER] = [EMULATOR]


def run(args, source=b"", status=0):
    p = subprocess.run(args, input=source, capture_output=True, timeout=30)
    assert p.returncode == status, (args, p.returncode, p.stderr, source[:300])
    if status == 0:
        assert not p.stderr, (args, p.stderr)
        return p.stdout
    assert not p.stdout and p.stderr, (args, p.stdout[:200], p.stderr)
    return p.stderr


def lower(source, status=0, args=()):
    outputs = [
        run([*runner, TMP / f"oarray-{host}", *args], source, status)
        for host, runner in RUNNERS.items()
    ]
    assert outputs[0] == outputs[-1], source[:300]
    return outputs[0]


def execute(name, source, compilers):
    file = TMP / (name + ".oil")
    file.write_bytes(source)
    images, outputs = {}, {}
    for host, runner in RUNNERS.items():
        compiler = [*runner, compilers / f"oil-{host}"]
        assert not run([*compiler, "check", *FLAGS, file])
        for target in (HOST, OTHER):
            exe = TMP / f"{name}-{host}-{target}"
            assert not run([*compiler, "build", *FLAGS, file, "-o", exe, "--target", target])
            data = exe.read_bytes()
            check_elf(data, target)
            assert images.setdefault(target, data) == data, (name, target)
            if host == target:
                outputs[host] = run([*runner, exe])
    return outputs


def program(name, source, expected, *, shared=False):
    output = lower(source)
    results = execute(name, output, SEEDS)
    for host, actual in results.items():
        assert actual == expected, (name, host, actual[:300], expected[:300])
    if shared:
        # Keep the record helpers as an independent path even after a seed refresh.
        assert b"fn OarrayGetU" in output and b"array_get(" not in output
        native = execute(name + "-native", source, TMP)
        lowered = execute(name + "-lowered", output, TMP)
        assert native == lowered == results, (name, native, lowered, results)
    return output


def matrix():
    """All 138 slots. Compare whole arrays to a separate copy after each edit."""
    functions, calls, lines = [], [], []
    for ty, scalar, values, replacements, new in [
        ("u64", "number", [MAX - i for i in range(8)], list(range(8)), "i"),
        ("bool", "flag", [True, False] * 4, [False, True] * 4, "i % 2 == 1"),
        ("i64", "signed", [MIN_I64, MAX_I64, -1, 0, -(2**40), 2**40, -23, 17],
         [MAX_I64, MIN_I64] * 4, f"if i % 2 == 0 {{ {MAX_I64} }} else {{ {MIN_I64} }}"),
        ("option<u64>", "count", ["some(0)", "none", f"some({MAX})", "none"],
         ["none", f"some({MAX})", "none", "some(0)"], f"if i%2==0 {{none}} else {{some({MAX})}}"),
        ("option<bool>", "status", ["none", "some(false)", "none", "some(true)"],
         ["some(true)", "none", "some(true)", "none"], "if i%2==0 {some(true)} else {none}"),
        ("option<bytes>", "label", ['some("")', "none", 'some("abc")', "none"],
         ["none", 'some("xyz")', "none", 'some("")'], 'if i%2==0 {none} else {some("xyz")}'),
    ]:
        for n in range(1, len(values) + 1):
            tag = scalar + str(n)
            base = values[:n]
            literal = ", ".join(str(x).lower() for x in base)
            show = f"dump{tag}"
            projections = " ".join(f"let k{i}={i};{scalar}(v[#{i}]);" for i in range(n))
            functions.append(f"fn {show}(v: [{ty}; {n}])->unit needs{{stdout}}{{{projections}}}")
            body = [f"let a: [{ty}; {n}] = [{literal},];"]
            for i in range(n):
                val = replacements[i]
                body.append(f"let k{i}={i};{show}(array_with(a, #{i}, {str(val).lower()}));")
                lines.extend([*base[:i], val, *base[i + 1:]])
            body.append(f"for i in range({n+1}) {{")
            body.append(f"match array_get(a,i) {{ ok(x) {{ {scalar}(x) }} err(k) {{ miss(k) }} }};")
            if n < len(values):
                body.append(f"match array_set(a,i,{new}) {{ ok(b) {{ {show}(b) }} err(k) {{ miss(k) }} }};")
            body.append("};")
            for i in range(n + 1):
                lines.append(base[i] if i < n else f"miss {i}")
                if n < len(values):
                    if i < n:
                        val = replacements[i]
                        lines.extend([*base[:i], val, *base[i + 1:]])
                    else:
                        lines.append(f"miss {i}")
            body.append(f"match array_get(a,{MAX}) {{ ok(x) {{ {scalar}(x) }} err(k) {{ miss(k) }} }};")
            lines.append(f"miss {MAX}")
            if n < len(values):
                body.append(f"match array_set(a,{MAX},a[0]) {{ ok(b) {{ {show}(b) }} err(k) {{ miss(k) }} }};")
                lines.append(f"miss {MAX}")
            body.append(f"{show}(a)")
            lines.extend(base)
            functions.append(f"fn test{tag}()->unit needs{{stdout}}{{" + "\n".join(body) + "}")
            calls.append(f"test{tag}();")
    source = "\n".join([
        'fn miss(i:u64)->unit needs{stdout}{write("miss ");print(i)}',
        'fn flag(b:bool)->unit needs{stdout}{print(if b {1} else {0})}',
        'fn number(x:u64)->unit needs{stdout}{print(x)}',
        'fn signed(x:i64)->unit needs{stdout}{print(x)}',
        'fn count(x:option<u64>)->unit needs{stdout}{match x{'
        'some(n){write("some(");write(n);print(")")} none{print("none")}}}',
        'fn status(x:option<bool>)->unit needs{stdout}{match x{'
        'some(b){print(if b {"some(true)"}else{"some(false)"})} none{print("none")}}}',
        r'fn label(x:option<bytes>)->unit needs{stdout}{match x{'
        r'some(s){write("some(\"");write(s);print("\")")} none{print("none")}}}',
        *functions, "fn main()->unit needs{stdout}{", *calls, "}",
    ])
    expected = "".join(f"{int(x) if isinstance(x, bool) else x}\n" for x in lines)
    # Keep all lets identical and change only fixed index operands.
    output = program("matrix", source.replace("#", "k").encode(), expected.encode())
    assert output == lower(source.replace("#", "").encode())
    assert output.count(b"record Oarray") == 40
    assert output.count(b"record OarraySigned(") == 1
    assert output.count(b"fn OarrayWith") == 138
    assert output.count(b"fn OarrayGet") == 36
    assert output.count(b"fn OarraySet") == 30
    assert b"native" not in output and b"cell(" not in output and b"slice" not in output


def shared_reads():
    # Distinguish the tag even when both a stored word and a bad index are MAX.
    body, expected = [], []
    for n in range(1, 9):
        words = [MAX - i for i in range(n)]
        body.append(f"let row{n}:[u64;{n}]={words};")
        body.append(f"for i in range({n + 1}) {{ show(array_get(row{n},i)) }};")
        expected.extend(f"ok {word}" for word in words)
        expected.append(f"err {n}")
        for index in (2**32, 2**63, MAX):
            body.append(f"show(array_get(row{n},{index}));")
            expected.append(f"err {index}")
    show = """
fn show(value: result<u64, u64>) -> unit needs { stdout } {
    match value {
        ok(v) { write("ok "); print(v) }
        err(k) { write("err "); print(k) }
    }
}
"""
    source = show + "fn main()->unit needs{stdout}{\n" + "\n".join(body) + "\n}"
    out = program("reads", source.encode(), ("\n".join(expected) + "\n").encode(), shared=True)
    assert out.count(b"fn OarrayGetU") == 8

    # Keep eight receiver words live across the inner read. An inner miss
    # can be a valid outer index (3). Only an outer hit reaches T after try.
    source = show + """
fn main() -> unit needs { stdout } {
    for i in range(4) { show(read(i)) };
    show(read(18446744073709551615))
}
fn read(i: u64) -> result<u64, u64> needs { stdout } {
    let word = try array_get(
        array_with([mark("A",10),11,12,13,14,15,16,mark("B",17)], 7, mark("W",77)),
        match array_get([mark("X",7),mark("Y",8),mark("Z",0)], mark("I",i)) {
            ok(slot) { mark("H ",slot) }
            err(index) { mark("M ",index) }
        }
    );
    write("T ");
    ok(word)
}
fn mark(tag: bytes, n: u64) -> u64 needs { stdout } { write(tag); n }
"""
    program("nested", source.encode(), b"ABWXYZIH T ok 77\nABWXYZIH err 8\nABWXYZIH T ok 10\n"
            b"ABWXYZIM T ok 13\nABWXYZIM err 18446744073709551615\n", shared=True)


def applications():
    # Native fixed indices support module constants. The options example uses a local.
    for host, runner in RUNNERS.items():
        for name in ("example.oil", "signed.oil", "options.oil", "records.oil"):
            error = run([*runner, TMP / f"oil-{host}", "check", *FLAGS, name], status=2)
            if name == "options.oil":
                offset = Path(name).read_bytes().index(b"last, some")
                assert error == f"unknown constant {offset}\n".encode(), (host, name, error)
            else:
                assert error.startswith(b"array element type must be u64 "), (host, name, error)
    out = program("channels", Path("example.oil").read_bytes(),
                  b"11 15 0 2\n11 15 65 2\ninvalid channel 4\n")
    assert out.count(b"record Oarray") == 3
    assert out.count(b"fn Oarray") == 5
    assert b"let masked = OarrayWithB4_2(all, false)" in out
    out = program("frame", FRAME, b"station 7 latest humidity 55%\nbad checksum\nchecksum 0 -> 49\n",
                  shared=True)
    assert b"let packet = OarrayWithU7_6(raw, value)" in out
    assert b"write(frame.OarrayItem5)" in out
    assert out.count(b"record Oarray") == 1

    # Force a forward-call restart after some edits. Projections, missed
    # updates and ignored values must still evaluate all inputs once.
    program("effects", b"""
fn main()->unit needs{stdout}{
    print([trace("A",1),trace("B",2),trace("C",3)][1]);
    print(array_with(base(), 0, trace("V",4))[1]);
    match array_set(base(),trace("I",2),trace("V",5)){
        ok(a){print(a[0])} err(k){print(k)}
    };
    match array_get(array_with(base(),1,trace("W",7)),trace("J",1)){
        ok(value){print(value)} err(k){print(k)}
    };
    if false && [trace("X",8) == 8][0] { print("bad") }
}
fn trace(tag:bytes,n:u64)->u64 needs{stdout}{write(tag);n}
fn base()->[u64;2]needs{stdout}{write("D");[8,9]}
""", b"ABC2\nDV9\nDIV2\nDWJ7\n")

    # Keep standard integer ranges, comments and strings intact. Exercise
    # array-valued folds, generic records, enum payloads and guarded matches.
    mixed = br"""
const N: u64 = 1 + 1;
record Pair<T>(x: T, y: T);
enum Packet { Row([u64; N]), Flag(bool) }
fn decode(p: Packet) -> [u64; (N * 3) / 3] {
    match p {
        Packet.Row(a) if a[N-1] == 2 { array_with(a, N - 1, 11) }
        Packet.Row(b) { b }
        Packet.Flag(f) { if f { [1,2] } else { [3,4] } }
    }
}
fn main()->unit needs{stdout}{
    // [oops] array_get( " [u64; 42] OarrayU2
    let pair: Pair<u64> = Pair(1, 2);
    let alias = decode(Packet.Row([pair.x, pair.y]));
    let v = fold i in range(4) with a = alias { array_with(a, 0, wrap_add(a[0],a[1])) };
    let limit: u8[1..=N] = 2;
    print(16 / limit);
    print(v[0]); print(alias[0]);
    print(decode(Packet.Flag(false))[1]);
    print(if[false,true][1] { "array_get([1], 0) \"[]\"" } else { "bad" })
} // no final LF"""
    out = program("mixed", mixed, b'8\n45\n1\n4\narray_get([1], 0) "[]"\n')
    assert b'// [oops] array_get( " [u64; 42] OarrayU2' in out and b'u8[1..=N]' in out
    plain = b'fn main()->unit needs{stdout}{print("[0]")} // array_set('
    assert program("plain", plain, b"[0]\n") == plain
    compiler = Path("../../oil.oil").read_bytes()
    assert lower(compiler) == compiler


def constant_operators():
    """Compare all operator pairs, with either grouping or none, to literal slots."""
    ops = [
        ("|", 1, operator.or_), ("^", 2, operator.xor), ("&", 3, operator.and_),
        ("+", 4, operator.add), ("-", 4, operator.sub), ("*", 5, operator.mul),
        ("/", 5, operator.floordiv), ("%", 5, operator.mod),
    ]
    prefix = "const X:u64=1007; const Y:u64[1..=20]=7*2; const Z:u64=3;"
    expressions, literals = [prefix], [prefix]
    calls, expected = [], []
    for (a, p, left), (b, q, right) in itertools.product(ops, repeat=2):
        first = right(left(1007, 14), 3)
        second = left(1007, right(14, 3))
        for expr, value in [(f"X{a}Y{b}Z", first if p >= q else second),
                            (f"(X{a}Y){b}Z", first), (f"X{a}(Y{b}Z)", second)]:
            slot = value % 8
            row = ",".join(map(str, range(slot + 1)))
            name = f"case{len(calls)}"
            # Bitwise and remainder intervals can be wider than a single
            # value. Check exact evaluation through aliases as well as consts.
            for lines, index, local, size in [
                (expressions, f"({expr})%8", f"({expr.lower()})%8", f"({expr})%8+1"),
                (literals, slot, slot, slot + 1),
            ]:
                lines.append(f"fn {name}()->unit needs{{stdout}}{{"
                             "let x=X^0;let y=Y&15;let z=(Z%4);"
                             f"let a:[u64;{size}]=[{row}];"
                             f"print(a[{index}]);print(array_with(a,{index},99)[{index}]);"
                             f"print(a[{local}]);print(array_with(a,{local},99)[{local}])}}")
            calls.append(f"{name}();")
            expected.append(f"{slot}\n99\n" * 2)
    main = "fn main()->unit needs{stdout}{" + "".join(calls) + "}"
    out = program("operators", "\n".join([*expressions, main]).encode(), "".join(expected).encode())
    assert out == lower("\n".join([*literals, main]).encode())
    assert out.count(b"fn OarrayWith") == 8
    return 2 * len(calls)


def index_aliases():
    # Check exact values against live Oil arithmetic. Restart main after
    # using the aliases, reuse slots in sibling blocks and preserve effects.
    source = b"""
const N:u64=4;
fn main()->unit needs{stdout}{
    let max=18446744073709551615;
    let high=max / 2 + 1;
    let two:u8[1..=7]=(N * 3 - 2) / 5;
    let mask=max & (N - 1);
    let last=((high | mask) ^ high) % N;
    let slot=last;
    let a=[0,1,2,-4];
    print(slot);
    if 0 > a[slot] {
        let b=array_with(a, mask, a[N - 1]+1);
        print(b[last]); print(a[slot])
    };
    let flags=array_with([false,false,false,false], slot, true);
    print(if flags[two + 1] { 1 } else { 0 });
    let row=[10,20,30,40];
    print(pick(row,true)); print(pick(row,false));
    let copy=fold i in range(2) with v=row {
        let k=two-1;
        array_with(v,k,wrap_add(v[k],v[k+1]))
    };
    print(copy[two-1]);
    let dynamic=slot();
    match array_get(row,dynamic){ok(x){print(x)} err(i){print(i)}};
    match array_get(row,max){ok(x){print(x)} err(i){print(i)}};
    match array_set(row,max,42){ok(x){print(x[0])} err(i){print(i)}}
}
fn pick(row:[u64;N],left:bool)->u64{
    let base=N/2;
    if left {let k=base-1; row[k]} else {let k=base; row[k]}
}
fn slot()->u64 needs{stdout}{write("called ");N}
"""
    out = program("aliases", source, b"3\n-3\n-4\n1\n20\n30\n80\ncalled 4\n" + f"{MAX}\n".encode() * 2)
    assert b"if 0 > a.OarrayItem3" in out
    assert b"let b=OarrayWithI4_3(a, a.OarrayItem3+1)" in out
    assert b"let dynamic=slot();" in out and b"OarrayGetU4(row,dynamic)" in out
    assert out.count(b"fn OarrayWith") == 3

    # All 64 live slots, including an unsigned alias of MAX. References
    # add no evaluator stack depth, even at the nesting limit.
    chain = f"let i0={MAX};" + "".join(f"let i{i}=i{i-1};" for i in range(1, 64))
    index = "(" * 511 + "i63%8" + ")" * 511
    body = ("fn main()->unit needs{stdout}{" + chain +
            "print(array_with([0,1,2,3,4,5,6,7],INDEX,42)[INDEX])}")
    out = program("alias-limit", body.replace("INDEX", index).encode(), b"42\n")
    assert out == lower(body.replace("INDEX", "7").encode())


def constant_limits():
    # A full table and 511 parentheses plus one pending operator in each
    # array position. No constant names or edits are lost across a restart.
    chain = "const C0:u64=1;\n" + "".join(f"const C{i}:u64=C{i-1}+1;\n" for i in range(1, 2048))
    size = "(" * 511 + "C2047/256" + ")" * 511
    slot = "(" * 511 + "C2046%8" + ")" * 511
    source = chain + f"""
fn main()->unit needs{{stdout}}{{
    let a:[i64;{size}]=[0,1,2,3,4,5,6,-5];
    print(a[{slot}]); print(adjust(a)[7])
}}
fn adjust(a:[i64;8])->[i64;8]{{
    if 0 > a[C2046 & 7] {{ array_with(a,{slot},a[C7-1]+1) }} else {{ a }}
}}
"""
    out = program("constant-limits", source.encode(), b"-5\n-4\n")
    assert chain.encode() in out and b"(((" not in out
    refused(chain + "const @Extra:u64=0;fn main()->unit{}", "too many constants")

    # All intermediates are unsigned, even with a signed or boolean receiver.
    program("wide", b"""
const MAX:u64=4294967295 * 4294967297;
const HIGH:u64=MAX / 2 + 1;
const LAST:u64[0..=7]=MAX % 8;
fn main()->unit needs{stdout}{
    let mask:[bool;MAX / (MAX / 8 + 1) + 1]=[false,false,false,false,false,false,false,false];
    let active=array_with(mask, (HIGH | LAST) % 8, true);
    if active[(MAX ^ HIGH) & 7] { print(7) };
    let a:[i64; MAX - (MAX - 2)]=[-5,6];
    print(a[(MAX * 1) / MAX]); print(a[MAX * 0])
}
""", b"7\n6\n-5\n")


def signed_arrays():
    out = program("signed", SIGNED, b"-3\n9223372036854775806\n-9223372036854775807\n"
                  b"invalid channel 3\n0\n-9223372036854775808\n")
    assert b"result<OarraySigned, u64>" in out and b"result<i64" not in out
    assert b"record OarrayI3(" in out and out.count(b"record Oarray") == 2

    # No scalar payload record is needed for constant reads and copies.
    # The proof for a local field follows its constant slot in either order.
    out = program("signed-guards", b"""
const N: u64 = 2;
enum Row { Data([i64; N]), Missing(bool) }
fn shift(a:[i64;N])->[i64;N] {
    let b = if a[N-1] < 0 { array_with(a,1,a[1]+1) } else { a };
    if -1 < b[0] { array_with(b,0,b[0]-1) } else { b }
}
fn show(row:Row)->unit needs{stdout}{
    match row {
        Row.Data(x) if x[0] > -9223372036854775808 { print(x[0]-1) }
        _ { print("minimum") }
    }
}
fn main()->unit needs{stdout}{
    let a = [9223372036854775807, -9223372036854775808];
    let b = shift(a);
    print(b[0]); print(b[1]); print(a[0]); print(a[1]);
    let c:[i64;2] = array_with([1,2],1,0-5);
    print(c[1]); print(shift([1,2])[0]);
    let d = fold i in range(2) with state = c { shift(state) };
    print(d[1]);
    show(Row.Data([0,2])); show(Row.Data([a[1],-0]))
}
""", b"9223372036854775806\n-9223372036854775807\n9223372036854775807\n"
     b"-9223372036854775808\n-5\n0\n-3\n-1\nminimum\n")
    assert b"OarraySigned" not in out

    # Exercise the full signed result boundary, including forwarding,
    # an explicitly constructed ok, a same-named error binding, a
    # failed update with effects, and a successful read used twice.
    program("signed-results", b"""
fn main()->unit needs{stdout}{
    let a:result<[i64;2],u64> = ok([1, 2]);
    let r:result<i64,u64> = array_get([0, 9],1);
    report(r); report(ok(9223372036854775807)); report(err(18446744073709551615));
    report(replace(a,0)); report(replace(a,2));
    report(replace(err(47),1));
    match array_set([tick("A",-1),tick("B",2)],index(),tick("V",-3)){
        ok(x){print(x[0])} err(x){print(x)}
    };
    let v = [-0,0-1,9223372036854775807];
    print(v[0]);print(v[1]);print(v[2])
}
fn tick(tag:bytes,n:i64)->i64 needs{stdout}{write(tag);n}
fn index()->u64 needs{stdout}{write("I");18446744073709551615}
fn report(r:result<i64,u64>)->unit needs{stdout}{
    match r {
        err(x){print(x)}
        ok(x){let y:i64=x;write(y);write(" ");print(x)}
    }
}
fn replace(r:result<[i64;2],u64>,i:u64)->result<i64,u64>{
    let a = try r;
    let b = try array_set(a,i,-9223372036854775808);
    let x = try array_get(b,i);
    ok(x)
}
""", b"9 9\n9223372036854775807 9223372036854775807\n18446744073709551615\n"
     b"-9223372036854775808 -9223372036854775808\n2\n47\nABIV18446744073709551615\n"
     b"0\n-1\n9223372036854775807\n")


def option_arrays():
    # Compare native option successes with the lowerer's private wrapper
    # independently of option arrays, which still need lowering.
    tagged = b"""fn report(r:result<option<bool>,u64>)->unit needs{stdout}{
    match r {
        ok(v){match v{some(b){print(if b{"on"}else{"off"})} none{print("empty")}}}
        err(k){print(k)}
    }
}
fn main()->unit needs{stdout}{report(ok(some(false)));report(ok(none));report(err(0))}
"""
    expected = b"off\nempty\n0\n"
    out = program("option-result-only", tagged, expected)
    assert out.count(b"record Oarray") == 1 and b"fn Oarray" not in out
    native = execute("option-result-native", tagged, SEEDS)
    assert native == {host: expected for host in RUNNERS}, native
    assert execute("option-result-stage", tagged, TMP) == native
    assert execute("option-result-wrapper", out, TMP) == native

    out = program("options", OPTIONS, b"0 -> empty\nempty -> empty\n42 -> empty\n"
                  b"invalid channel 3\noriginal 18446744073709551615\n")
    assert out.count(b"record Oarray") == 2
    assert b"record OarrayOptU(OarrayValue: option<u64>);" in out
    assert b"result<OarrayOptU, u64>" in out and b"result<option" not in out
    assert b"show(old.OarrayValue)" in out and b"show(samples.OarrayItem2)" in out

    # Four inline options exactly fill a record. No dynamic read means
    # there is no payload wrapper. The fold's initial none takes its type
    # from the return annotation. Bare names still take precedence.
    out = program("option-fixed", b"""
const N:u64=2*2;
fn flags()->[option<bool>;N]{
    fold i in range(2) with v=[none,none,none,none] {
        let k=N-1;
        array_with(array_with(v,k,if i==0{none}else{some(false)}),0,some(true))
    }
}
fn show(v:option<bool>)->unit needs{stdout}{
    match v{some(b){print(if b{"on"}else{"off"})} none{print("empty")}}
}
fn full(a:[option<bool>;4],b:[option<bool>;4])->unit needs{stdout}{
    let c=a;let d=b;let e=c;let f=d;let g=e;let h=f;
    show(g[0]); show(h[0]); show(h[3]); show(g[2])
}
fn main()->unit needs{stdout}{
    let a=flags();
    let b=array_with(a,0,none);
    full(a,b); show([none][0]);
    let none=some(false); let some=some(true);
    let c=[none,some]; show(c[0]); show(c[1])
}
""", b"on\nempty\noff\nempty\nempty\noff\non\n")
    assert out.count(b"record Oarray") == 3 and b"record OarrayOptB(" not in out

    # Trace evaluation even on a failed update. Exercise explicit and
    # inferred results, both orders of matching, and two uses of one read.
    out = program("option-results", b"""
fn main()->unit needs{stdout}{
    let r:result<option<bytes>,u64>=array_get([none,some("")],0);
    show(r); show(ok(none)); show(ok(some(""))); show(err(0));
    let changed:result<[option<bytes>;2],u64>=array_set([none,none],1,some("new"));
    show(pick(changed,1)); show(pick(ok([none,some("x")]),0));
    show(pick(err(47),1)); show(pick(ok([none,none]),2));
    match array_set(base(),index(),value("V",none)){
        ok(row){show(array_get(row,0))} err(k){print(k)}
    };
    show(array_get(array_with(base(),0,value("W",some("ok"))),0))
}
fn value(mark:bytes,x:option<bytes>)->option<bytes> needs{stdout}{write(mark);x}
fn base()->[option<bytes>;2]needs{stdout}{[value("A",some("")),value("B",none)]}
fn index()->u64 needs{stdout}{write("I");18446744073709551615}
fn pick(input:result<[option<bytes>;2],u64>,i:u64)->result<option<bytes>,u64>{
    let row=try input;
    let x=try array_get(row,i);
    let copy:option<bytes>=x;
    ok(copy)
}
fn show(r:result<option<bytes>,u64>)->unit needs{stdout}{
    match r {
        err(x){write("miss ");print(x)}
        ok(x){
            let copy=x;
            match x{none{write("-")} some(s){write("<");write(s);write(">")}};
            match copy{some(s){print(len(s))} none{print("-")}}
        }
    }
}
""", b"--\n--\n<>0\nmiss 0\n<new>3\n--\nmiss 47\nmiss 2\n"
     b"ABIV18446744073709551615\nABW<ok>2\n")
    assert b"ok(OarrayOptBytes(none))" in out and b"ok(OarrayOptBytes(copy))" in out
    assert b"copy=x.OarrayValue;" in out and b'write("miss ");print(x)' in out

    # Six inline words plus the enum and result tags fill all eight
    # registers. Cross every presence pattern with both result arms.
    calls, expected = [], []
    for arm, prefix in [("ok", "+"), ("err", "-")]:
        for mask in range(8):
            row = [x if mask & (1 << i) else "none"
                   for i, x in enumerate(["some(false)", "some(true)", "some(false)"])]
            calls.append(f"show({arm}(Batch.Row([{','.join(row)}])));")
            expected.append(prefix + "".join("." if v == "none" else "010"[i]
                                             for i, v in enumerate(row)))
        calls.append(f"show({arm}(Batch.Empty(0)));")
        expected.append(prefix + "empty")
    source = """
enum Batch { Row([option<bool>;3]), Empty(u64) }
fn relay(r:result<Batch,Batch>)->result<Batch,Batch>{let b=try r;ok(b)}
fn flag(x:option<bool>)->unit needs{stdout}{
    match x{none{write(".")} some(b){write(if b{"1"}else{"0"})}}
}
fn dump(b:Batch)->unit needs{stdout}{
    match b{
        Batch.Row(a){flag(a[0]);flag(a[1]);flag(a[2]);print("")}
        Batch.Empty(n){print("empty")}
    }
}
fn show(r:result<Batch,Batch>)->unit needs{stdout}{
    match relay(r){ok(b){write("+");dump(b)} err(b){write("-");dump(b)}}
}
fn main()->unit needs{stdout}{
""" + "\n".join(calls) + "}"
    program("option-tags", source.encode(), ("\n".join(expected) + "\n").encode())


def record_matrix():
    """Read every field of all 56 slots across the 20 fitting (width, length) pairs."""
    types, functions, calls, expected = [], [], [], []
    for words in range(1, 9):
        ty = f"Row{words}"
        fields = ",".join(f"f{j}:u64" for j in range(words))
        types.append(f"record {ty}({fields});")
        prints = "".join(f"print(v.f{j});" for j in range(words))
        functions.append(f"fn show{ty}(v:{ty})->unit needs{{stdout}}{{{prints}}}")
        for n in range(1, 8 // words + 1):
            tag = f"{words}_{n}"
            show = f"dump{tag}"
            reads = "".join(f"show{ty}(a[{i}]);" for i in range(n))
            functions.append(f"fn {show}(a:[{ty};{n}])->unit needs{{stdout}}{{{reads}}}")
            base = [list(range(i * words, (i + 1) * words)) for i in range(n)]
            replacement = [MAX - j for j in range(words)]
            items = [ty + "(" + ",".join(map(str, row)) + ")" for row in [*base, replacement]]
            body = [f"let a=[{','.join(items[:-1])},];let new={items[-1]};"]
            for i in range(n):
                body.append(f"{show}(array_with(a,{i},new));")
                expected.extend([*base[:i], replacement, *base[i+1:]])
            for i in [*range(n + 1), MAX]:
                if words <= 7:
                    body.append(f"match array_get(a,{i}){{ok(v){{show{ty}(v)}}err(k){{print(k)}}}};")
                    expected.append(base[i] if i < n else [i])
                if words * n <= 7:
                    body.append(f"match array_set(a,{i},new){{ok(b){{{show}(b)}}err(k){{print(k)}}}};")
                    if i < n:
                        expected.extend([*base[:i], replacement, *base[i+1:]])
                    else:
                        expected.append([i])
            body.append(f"{show}(a)")
            expected.extend(base)
            functions.append(f"fn test{tag}()->unit needs{{stdout}}{{" + "\n".join(body) + "}")
            calls.append(f"test{tag}();")
    source = "\n".join([*types, *functions, "fn main()->unit needs{stdout}{", *calls, "}"])
    output = program("record-matrix", source.encode(),
                     "".join(f"{v}\n" for row in expected for v in row).encode())
    assert output.count(b"record OarrayR") == output.count(b"fn OarrayMakeR") == 20
    assert output.count(b"fn OarrayReadR") == output.count(b"fn OarrayWithR") == 56
    assert output.count(b"fn OarrayGetR") == 19
    assert output.count(b"fn OarraySetR") == 16
    assert b"native" not in output and b"cell(" not in output and b"slice" not in output


def record_arrays():
    out = program("records", RECORDS, b"sealed 12\nsealed 8\ninvalid batch 2\nopen 7\n")
    assert out.count(b"record OarrayR2_Batch(") == 1
    assert out.count(b"u64[1..=1000]") == 2
    assert b"-> result<Batch, u64>" in out and b"-> result<OarrayR2_Batch, u64>" in out

    # Recheck a forward call after a fixed read. A projection may start
    # at another edit. Trace receivers, ignored items and failed updates.
    out = program("record-effects", b"""
record Sample(label:option<bytes>,value:i64);
enum Batch { Row([Sample;2]), Empty(bool) }
fn main()->unit needs{stdout}{
    let last=1;
    print([Sample(none,0),Sample(some(""),-1)][last].value);
    show([item("A",none,0),item("B",some(""),-1)][0]);
    show(array_with(base(),last,item("V",some("new"),-2))[last]);
    match array_set(base(),index(),item("W",some("bad"),1)){
        ok(a){show(a[0])} err(k){print(k)}
    };
    match array_get(base(),index()){ok(v){show(v)} err(k){print(k)}};
    let b=Batch.Row(base());
    match revise(ok(b),0){
        ok(batch){match batch{Batch.Row(a){show(a[0]);show(a[1])} Batch.Empty(x){}}}
        err(k){print(k)}
    };
    match revise(ok(b),2){ok(batch){print("bad")} err(k){print(k)}};
    show((if true{base()}else{base()})[0])
}
fn item(mark:bytes,label:option<bytes>,v:i64)->Sample needs{stdout}{write(mark);Sample(label,v)}
fn base()->[Sample;2]needs{stdout}{
    [item("C",some(""),-9223372036854775808),item("D",none,9223372036854775807)]
}
fn index()->u64 needs{stdout}{write("I");18446744073709551615}
fn show(v:Sample)->unit needs{stdout}{
    match v.label{none{write("-")} some(s){write("<");write(s);write(">")}};
    print(v.value)
}
fn revise(r:result<Batch,u64>,i:u64)->result<Batch,u64>{
    let batch=try r;
    match batch{
        Batch.Row(a){
            let old=try array_get(a,i);
            let b=try array_set(a,i,Sample(label:some("ok"),..old));
            ok(Batch.Row(b))
        }
        Batch.Empty(x){err(i)}
    }
}
""", b"-1\nAB-0\nCDV<new>-2\nCDIW18446744073709551615\nCDI18446744073709551615\n"
     b"CD<ok>-9223372036854775808\n-9223372036854775807\n2\nCD<>-9223372036854775808\n")
    assert out.count(b"record OarrayR2_Sample(") == 1
    assert b"OarrayReadR2_Sample_1(OarrayWithR2_Sample_1(" in out

    # The private declarations precede these constants. Reproduce exact
    # signed and unsigned endpoints, including extreme and narrow ranges.
    out = program("record-bounds", b"""
const N:u64=2;
const MAX:u64=18446744073709551615;
record Scale(n:u8[1..=N*2],shift:i8[-11..=7],enabled:bool);
record Limit(low:i64[-9223372036854775808..=-1],high:u64[MAX-1..=MAX]);
fn main()->unit needs{stdout}{
    let a=[Scale(2,-11,true),Scale(4,7,false)];
    let b=fold i in range(N) with row=a{array_with(row,0,row[1])};
    print(40/b[0].n);print(b[1].shift+1);
    if[a[0],b[0]][0].enabled{print(a[0].shift)};
    let v=[Limit(-9223372036854775808,MAX),Limit(-1,MAX-1)];
    match array_get(v,0){ok(p){print(p.low+1);print(p.high-1)}err(k){print(k)}};
    print((match array_set(a,0,a[1]){ok(c){c}err(k){a}})[0].shift)
}
""", b"10\n8\n-11\n-9223372036854775807\n18446744073709551614\n7\n")
    for field in (b"u64[1..=4]", b"i64[-11..=7]", b"i64[-9223372036854775808..=-1]",
                  b"u64[18446744073709551614..=18446744073709551615]"):
        assert out.split(b"const N:")[0].count(field) == 2, field


def refused(marked, message, *, shared=False):
    """Demand the entire diagnostic at the marked input byte, with no output."""
    source = marked.encode()
    assert source.count(b"@") == 1, marked
    at = source.index(b"@")
    source = source.replace(b"@", b"")
    stderr = lower(source, 2)
    assert stderr == f"{message} {at}\n".encode(), (marked, at, message, stderr)
    if shared:
        file = TMP / "bad-read.oil"
        file.write_bytes(source)
        for host, runner in RUNNERS.items():
            native = run([*runner, TMP / f"oil-{host}", "check", *FLAGS, file], status=2)
            assert native == stderr, (host, marked, native, stderr)


def constant_rejections(fixed, immutable):
    prefix = f"// UTF-8 π\r\nconst N:u64=2;const MAX:u64={MAX};fn main()->unit{{let i=wrap_add(1,0);"
    bounds = "array index out of bounds"
    length = "array length must be 1..8"
    for template, is_length in [
        ("let a:[u64;{}]=[1,2];", True),
        ("let x=[1,2][{}];", False),
        ("let b=array_with([1,2],{},3);", False),
    ]:
        # An otherwise valid final value cannot hide a bad intermediate.
        for expr, error in [
            (f"N + (@{MAX + 1} & 0)", "integer overflow"),
            ("(MAX @+ 1) % N + 1", "possible addition overflow"),
            ("(N @- 3) + N", "possible underflow"),
            ("((MAX/2+1) @* 2) % N + 1", "possible multiplication overflow"),
            ("N @/ (N-N)", "possible division by zero"),
            ("N @% (N-N)", "possible division by zero"),
            ("(N @== 1)", "expected unsigned constant operator"),
            ("N @&& 1", "expected unsigned constant operator"),
            ("(N - 1@", "expected ) in array constant"),
            ("N - (@-1)", "expected constant expression" if is_length else "array index must be u64"),
            ("N - (@i)", "array length cannot use a local binding" if is_length else fixed),
            ("1 + (@wrap_add(0,0))", "call in constant expression" if is_length else fixed),
            ("1 + @missing", "unknown constant" if is_length else fixed),
            ("(" * 512 + "1 @+ 0" + ")" * 512, "constant expression nesting limit"),
            ("@(N - N)" if is_length else "@(N + N) / 2", length if is_length else bounds),
            ("@MAX - 1", length if is_length else bounds),
        ]:
            yield prefix + template.format(expr) + "}", error

    for old, new, error in [
        ("CHECK + 1]", "@CHECK + 3]", length),
        ("frame[WORDS - 1]", "frame[@(WORDS - 1) + 1]", bounds),
        ("raw, HEADER + SAMPLES * FIELDS", "raw, @HEADER + SAMPLES * FIELDS + 1", bounds),
        ("packet, CHECK - 1", "packet, CHECK @- WORDS", "possible underflow"),
        ("packet[CHECK - 1]", "packet[CHECK + (@value % 2)]", fixed),
    ]:
        assert FRAME.count(old.encode()) == 1, old
        yield FRAME.decode().replace(old, new), error

    for expr in ["N", "N + (i - 1)", "N + [0][0]", "MAX + 1", "N / 0"]:
        yield prefix + f"let a=[1,2];a[{expr}] @= 0;}}", immutable
    yield "const N:u64=@M;const M:u64=1;fn main()->unit{let a:[bool;N]=[true];}", "unknown constant"
    yield "const N:u64=1;fn main()->unit{let @N=0;let a=[0][N];}", "shadowed binding"
    yield "const @N:u64[1..=8]=3*3;fn main()->unit{}", "constant outside declared range"
    yield prefix + "let a=[0,1];if a[N-1]>0 {let b=a[N-2] @- 1;}}", "possible underflow"
    yield prefix + "let a=[0,1][N-1];let b:u64[0..=@i]=1;}", "expected integer bound"


def alias_rejections(fixed):
    bounds = "array index out of bounds"
    # The same one-past index fails for both operations on every shape.
    for n in range(1, 9):
        for value in ("0", "-1", "true"):
            row = ",".join([value] * n)
            start = f"fn main()->unit{{let a=[{row}];let last={n}-1;let end=last+1;"
            yield start + "let x=a[@end];}", bounds
            yield start + f"let x=array_with(a,@end,{value});}}", bounds

    prefix = ("// UTF-8 π\r\nfn tick()->u64[1..=1] needs{stdout}{print(1);1}"
              "fn test(p:u64[0..=1])->unit needs{stdout}{let a=[10,20];")
    suffix = "}fn main()->unit{}"
    for access in ("let x=a[{}];", "let x=array_with(a,{},99);"):
        # Keep exact u64 values until the complete index has been checked.
        decl = f"let one=1;let n=one+1;let max={MAX};let high=max/2+1;"
        for index, message in [
            ("@n", bounds), ("@(one+1)", bounds), ("@max", bounds),
            ("@high | one", bounds), ("(max @+ one) & 1", "possible addition overflow"),
            ("(one @- n) & 1", "possible underflow"),
            ("(high @* n) % n", "possible multiplication overflow"),
            ("one @/ (n-n)", "possible division by zero"),
            ("one @% (n-n)", "possible division by zero"),
        ]:
            yield prefix + decl + access.format(index) + suffix, message

        # A known range, branch fact or accidental singleton does not
        # make an initializer a constant expression. Keep calls dynamic,
        # including a function with the same name as a valid alias.
        for setup in [
            "let i=p;", "let k=p;let i=k+0;", "let i=p*0;",
            "let i=if true{1}else{1};", "let i=tick();", "let tick=0;let i=tick();",
            "let i=wrap_add(0,1);", "let i=a[0];", "let i=true;", "let i:i64=1;",
            "if true{let i=0;};", "if true{let i=0;};let i=p;",
            "if true{let i=0;};let j=1;", "if true{let i=0;};let i:i64=0;",
        ]:
            yield prefix + setup + access.format("1 + (@i & 0)") + suffix, fixed
        for before, after in [
            ("if p==0{let i=p;", "}"),
            ("if true{let i=0;};for i in range(2){", "}"),
            ("if true{let i=0;};match array_get(a,p){ok(i){", "}err(x){}}"),
            ("if true{let i=0;};match array_get(a,p){ok(x){}err(i){", "}}"),
            ("if true{let i=0;};if true{let i=0;}else{let i=p;", "}"),
            ("let z=fold j in range(2) with i=0{", "j};"),
        ]:
            yield prefix + before + access.format("@i") + after + suffix, fixed
        yield prefix + "let tick=0;" + access.format("@tick()") + suffix, fixed
        yield prefix + "let true=0;" + access.format("@true") + suffix, fixed
        yield prefix + access.format("@i") + "let i=0;" + suffix, fixed
        yield ("fn seed()->unit{let i=0;}fn f(i:u64)->unit{let a=[0,1];" +
               access.format("@i") + suffix), fixed
        yield ("fn f(a:[u64;2])->result{if true{let i=0;};let i=try array_get(a,0);" +
               access.format("@i") + "ok(0)" + suffix), fixed

    # A let must still pass Oil's normal checks before it supplies a value.
    for initializer, message in [
        (f"let i=({MAX} @+ 1)%2;", "possible addition overflow"),
        ("let i=0 @- 1;", "possible underflow"),
        ("let i=1 @/ 0;", "possible division by zero"),
        ("let @i:u8[0..=1]=2;", "binding outside declared range"),
        ("let i=@i;", "unknown binding"),
        ("let i=0;let @i=1;", "shadowed binding"),
    ]:
        yield prefix + initializer + "let x=a[i];" + suffix, message

    # A valid index proof only identifies a slot. Element bounds still
    # belong to that slot, on that binding, inside that guard.
    for expression in ["a[j]", "b[i]", "a[i-1]"]:
        yield ("fn main()->unit{let a=[0,-1];let b=a;let i=1;let j=i-1;"
               "if a[i]<0{let x=" + expression + " @+ 1;}}"), "possible i64 overflow"
    yield "fn main()->unit{let i=0;let a=[-1];if a[i]<0{};let x=a[i] @+ 1;}", "possible i64 overflow"
    yield "fn main()->unit{let i=1;let k=i;let a:[u64;@k]=[1];}", "array length cannot use a local binding"
    yield "fn main()->unit{let i=1;let k=i;let a:u8[0..=@k]=1;}", "expected integer bound"
    yield "fn main()->unit{let i=1;let k=i;let a=[0][@k];}", bounds


def option_rejections(fixed, immutable):
    prefix = "// UTF-8 π\r\nfn main()->unit{"
    for ty, value, plain, wrong in [
        ("u64", "some(0)", "0", "some(false)"),
        ("bool", "some(false)", "false", 'some("")'),
        ("bytes", 'some("")', '""', "some(0)"),
    ]:
        opt = f"option<{ty}>"
        for n in ("0", "2+3", str(MAX)):
            yield prefix + f"let a:[{opt};@{n}]=[none];}}", "option array length must be 1..4"
        row = f"[{value},none,{value},none]"
        yield prefix + f"let a={row[:-1]},@none];}}", "option array literal exceeds 4 elements"
        yield prefix + f"let a={row};let r=array_set(@a,0,none);}}", \
            "array_set result supports at most 3 option elements"
        yield prefix + f"let r:result<@[{opt};4],u64>=err(0);}}", "invalid result payload type"
        yield f"enum Row{{Big(@[{opt};4])}}fn main()->unit{{}}", "invalid variant payload type"
        for n in range(1, 5):
            base = prefix + f"let a:[{opt};{n}]=[{','.join(['none']*n)}];let end={n};"
            yield base + "let x=a[@end];}", "array index out of bounds"
            yield base + "let x=array_with(a,@end,none);}", "array index out of bounds"
        base = prefix + f"let a=[{value},none];"
        for replacement in [plain, wrong, "ok(0)", "a"]:
            for op in ["array_set", "array_with"]:
                yield base + f"let r={op}(a,0,@{replacement});}}", "array replacement type mismatch"
        for item in [plain, wrong]:
            message = BAD_ELEMENT if ty == "bytes" and item == plain else "mixed array element types"
            yield base + f"let b=[a[0],@{item}];}}", message
            yield base + f"let r:result<{opt},u64>=ok(@{item});}}", "result payload type mismatch"
        # These all have overlapping layouts. The private result payload
        # must not unify with an array, a different option or a plain scalar.
        for binding in [
            f"x:{ty}=a[0]", f"x:{opt}=array_get(a,0)",
            f"x:result<{ty},u64>=array_get(a,0)",
            f"x:result<[{opt};1],u64>=array_get(a,0)",
            f"x:result<{opt},u64>=array_set([{value}],0,none)",
            f"x:result<{opt},u64>=array_get([{wrong}],0)",
            f"x:[{opt};1]=[{wrong}]",
        ]:
            yield base + "let " + binding + "@;}", "binding type mismatch"
        yield base + "let r=array_get(a,@a[0]);}", "array index must be u64"
        yield base + "let r=array_set(a,@a[0],none);}", "array index must be u64"
        yield base + "let k=a[0];let r=a[@k];}", fixed
        yield base + "a[0] @= none;}", immutable
        yield base + "let x=@try a[0];}", "try expects result"
        yield base + "match a[0]{@ok(v){} err(i){}}}", "expected some or none"
        yield base + "match array_get(a,0){@some(v){} none{}}}", "expected ok or err"
        yield base + "match array_get(a,0){ok(v){let x=v@[0];} err(i){}}}", "expected an array"
    for payload in ["i64", "u8", "u64[0..=1]", "slice", "unit", "[u64;1]",
                    "option<u64>", "result<u64,u64>"]:
        for declared in [f"[option<@{payload}>;1]", f"result<option<@{payload}>,u64>"]:
            yield prefix + f"let a:{declared}=[none];}}", "invalid option payload type"
    for snippet, message in [
        ("let x=[@none,some(0)];", "cannot infer option payload"),
        ("let x=[some(@-1)];", "invalid option payload type"),
        ("let x=[some(@some(0))];", "invalid option payload type"),
        ("let x=[some(0),@none()];", "none takes no payload"),
        ("let x=[0,@some(0)];", "mixed array element types"),
        ("let x=[true,@some(false)];", "mixed array element types"),
        ("let x=array_with([1],0,@some(1));", "array replacement type mismatch"),
        ("let x=array_set([true],0,@some(false));", "array replacement type mismatch"),
        ("let none=0;let x:[option<u64>;1]=[none]@;", "binding type mismatch"),
        ("let x:option<@[option<u64>;1]>=none;", "invalid option payload type"),
        ("let x:result<@option<u64>,bool>=ok(none);", "invalid result payload type"),
        ("let x:result<@option<u64>,u8>=ok(none);", "invalid result payload type"),
        ("let x:result<option<u64>,@u64[0..=1]>=ok(none);", "invalid result payload type"),
        ("let x:result<u64,@option<bool>>=ok(1);", "invalid result payload type"),
        ("let x:result<option<u64>,u64>=err(@some(0));", "result payload type mismatch"),
        ("let x:result<option<u64>,u64>=array_get([0],0)@;", "binding type mismatch"),
        ("let x:result<option<u64>,u64>=array_get([-1],0)@;", "binding type mismatch"),
        ("let x=[some(true)];if x[0] @{}", "expected bool"),
        ("let x=[some(0)];let b=x[0]==x[0]@;", "invalid comparison"),
        ("let x=[some(1)];match x[0]{some(n){let v=n@-1;} none{}}", "possible underflow"),
        ("match array_get([some(1)],0){ok(x){match x{some(n){let v=n@-1;} none{}}} err(k){}}",
         "possible underflow"),
        ("let a=[some(0),none];let b=if true{a}else{[0,0]}@;", "branches have different types"),
        ("let a=fold i in range(2) with v=[some(0)]{[some(false)]}@;", "fold type changed"),
        ("let x=@OarrayOptU(some(1));", "Oarray prefix is reserved"),
    ]:
        yield prefix + snippet + "}", message
    for param, arg, message in [
        ("option<u64>", "[some(0)]", "option argument mismatch"),
        ("[option<u64>;1]", "[0]", "record argument mismatch"),
        ("[option<u64>;1]", "[some(false)]", "record argument mismatch"),
        ("result<option<u64>,u64>", "array_get([some(false)],0)", "result argument mismatch"),
    ]:
        yield f"fn f(a:{param})->unit{{}}fn main()->unit{{@f({arg})}}", message
    yield ("record Item(v:option<u64>);fn main()->unit{"
           "let r:result<Item,u64>=array_get([some(0)],0)@;}"), "binding type mismatch"
    yield ("fn f(a:[option<bool>;4],b:[option<bool>;4],x:u64)->unit@{}"
           "fn main()->unit{}"), "too many argument slots"
    copies = "".join(f"let a{i}=a;" for i in range(7))
    yield (prefix + "let a:[option<u64>;4]=[none,none,none,none];" + copies +
           "let @extra=0;}"), "too many local slots (limit 64)"


def record_rejections(fixed, immutable):
    # Same representation across different nominal types, an unwrapped
    # record, a one-element array of records and a scalar array.
    records = ("record A(v:u64);record B(v:u64);record Pair(x:u64,y:u64);"
               "record Box<T>(x:T);enum E{One(A)}")
    start = records + "fn main()->unit{let a=[A(1),A(2)];"
    for binding in [
        "b:[B;2]=a", "b:[u64;2]=a", "b:Pair=a", "b:[Pair;1]=a", "b:[A;1]=a",
        "b:A=[A(1)]", "b:[A;1]=A(1)", "b:B=a[0]", "b:u64=a[0]",
        "b:result<B,u64>=array_get(a,0)", "b:result<[A;1],u64>=array_get(a,0)",
        "b:result<[B;2],u64>=array_set(a,0,A(0))", "b:result<Pair,u64>=array_set(a,0,A(0))",
    ]:
        yield start + "let " + binding + "@;}", "binding type mismatch"
    for replacement in ["B(1)", "1", "[A(1)]", "Pair(1,2)"]:
        for op in ["array_set", "array_with"]:
            yield start + f"let r={op}(a,0,@{replacement});}}", "array replacement type mismatch"
    for snippet, message in [
        ("let v=[a[0],@B(0)];", "mixed array element types"),
        ("let v=[a[0],@0];", "mixed array element types"),
        ("let v=if true{a}else{[B(1),B(2)]}@;", "branches have different types"),
        ("let v=a.@v;", "unknown field"),
        ("let v=a[0].@bad;", "unknown field"),
        ("let v=a[0]@[0];", "expected an array"),
        ("let v=array_get(@a[0],0);", "expected an array"),
        ("let v=array_set(a,@a[0],A(0));", "array index must be u64"),
        ("let k=a[0].v;let v=a[@k];", fixed),
        ("a[1] @= A(5);", immutable),
        ("let v=a[@1+1];", "array index out of bounds"),
        ("let v=array_with(a,@2,A(0));", "array index out of bounds"),
        ("let v=[@a];", BAD_ELEMENT),
        ("let v=[@E.One(A(0))];", BAD_ELEMENT),
        ("let v=[@Box(0)];", BAD_ELEMENT),
        ("let v:[@Box<u64>;1]=[Box(1)];", BAD_TYPE),
        ("let v:[@E;1]=[E.One(A(1))];", BAD_TYPE),
        ("let v=@OarrayMakeR2_A(A(0),A(1));", "Oarray prefix is reserved"),
        ("let v=1@/a[0].v;", "possible division by zero"),
        ("let x=a[0];if x.v>0{let v=1@/a[0].v;}", "possible division by zero"),
        ("match array_get(a,0){ok(v){let x=v.v @+ 1;}err(k){}}", "possible addition overflow"),
        ("let v=[Pair(1,2),Pair(3,4),Pair(5,6),Pair(7,8),@Pair(9,0)];",
         "record array literal exceeds 8 words"),
        ("let r=array_set(@[Pair(1,2),Pair(3,4),Pair(5,6),Pair(7,8)],0,Pair(1,1));",
         "array_set result supports at most 7 record words"),
        ("let r:result<@[Pair;4],u64>=err(0);", "invalid result payload type"),
    ]:
        yield start + snippet + "}", message
    for length in ("0", "2+3", str(2**63 + 1), str(MAX)):
        yield start + f"let v:[Pair;@{length}]=a;}}", "record array length must fit in 1..8 words"
    yield records + "fn f(b:[B;2])->unit{}fn main()->unit{@f([A(1),A(2)])}", "record argument mismatch"
    yield records + "enum Bad{Big(@[Pair;4])}fn main()->unit{}", "invalid variant payload type"
    yield ("record Full(a:option<bool>,b:option<u64>,c:option<bytes>,d:option<bool>);"
           "fn main()->unit{let a=[Full(none,none,none,none)];let v=array_get(@a,0);}"), \
        "array_get result supports at most 7 record words"
    yield ("record Item(x:option<bool>,y:bool);fn main()->unit{"
           "let x=Item(none,true);let a=[x,x,@x];}"), "record array literal exceeds 8 words"
    for old, new in [("36, 3", "36, @0"), ("32, 4", "32, @1001")]:
        yield RECORDS.decode().replace(old, new), "field outside declared range"


def rejections():
    # An @ marks the exact diagnostic byte, before any text is rewritten.
    constant = "expected constant array index (use array_get or array_set for dynamic access)"
    immutable = "arrays are immutable (use array_with or array_set)"
    shared = [
        ("let a=array_get(@);", "expected an array argument"),
        ("let a=array_get([0]@);", "expected array index argument"),
        ("let a=array_get(@true,1);", "expected an array"),
        ("let a=array_get([0],@false);", "array index must be u64"),
        ("let a=array_get([0],@-1);", "array index must be u64"),
        ("let a=array_get([0],1,@2);", "expected ) after array operation"),
        ("let a:u64=array_get([0],0)@;", "binding type mismatch"),
        ("let a=array_get([0],0)@[0];", "expected an array"),
        ("let a=array_get([@cell(0)],0);", "missing effect"),
        ("let a=array_get([0],@cell(0));", "missing effect"),
        ("for i in range(2){let a=array_get([1],if i==1{@break;0}else{i});}",
         "loop control with pending operands"),
    ]
    cases = [
        ("let a:[u64; @0]=[0];", "array length must be 1..8"),
        ("let a:[bool; @9]=[false];", "array length must be 1..8"),
        ("let a:[u64; @18446744073709551615]=[1];", "array length must be 1..8"),
        ("let a:[@u8; 2]=[1,2];", BAD_TYPE),
        ("let a:[@[u64;1]; 1]=[[1]];", BAD_TYPE),
        ("let a:[u64@, 1]=[1];", "expected ; before array length"),
        ("let a:[u64; @]=[1];", "expected constant expression"),
        ("let a:[u64; @unknown]=[1];", "unknown constant"),
        ("let a:[u64; 18446744073709551615 @+ 2]=[1];", "possible addition overflow"),
        ("let a:[u64; 3@=[1];", "expected ] after array length"),
        ("let a:[bool; 1]=[1]@;", "binding type mismatch"),
        ("let a:[u64; 2]=[1]@;", "binding type mismatch"),
        ("let a=[@];", "empty array literal"),
        ("let a=[0,1,2,3,4,5,6,7,@8];", "array literal exceeds 8 elements"),
        ("let a=[true,@0];", "mixed array element types"),
        ("let a=[0,@false];", "mixed array element types"),
        ("let a=[@[1]];", BAD_ELEMENT),
        ('let a=[@"bytes"];', BAD_ELEMENT),
        ("let a=[@array_get([0], 0)];", BAD_ELEMENT),
        ("let a=[1 @2];", "expected , or ] in array literal"),
        ("let a=[1,2@;", "expected , or ] in array literal"),
        ("let a=[1,@,2];", "expected expression"),
        ("let a=[1][@1];", "array index out of bounds"),
        ("let a=[false][@18446744073709551615];", "array index out of bounds"),
        ("let a=[1][@18446744073709551616];", "integer overflow"),
        ("let a=[1][1 @/ 0];", "possible division by zero"),
        ("let a=[1][0 @- 1];", "possible underflow"),
        ("let a=[1][0@..=1];", "expected ] after array index"),
        ("let a=[1][@];", "expected constant expression"),
        ("let a=[1][0]@[0];", "expected an array"),
        ("let a=0@[0];", "expected an array"),
        ("let i=1;let v=[0][@i];", "array index out of bounds"),
        ("let a=[true];a[0] @= false;", immutable),
        ("let a=array_with([1], @1, 0);", "array index out of bounds"),
        ("let i=1;let a=array_with([1],@i,0);", "array index out of bounds"),
        ("let a=array_with([1], @put_cell(0,0), 0);", constant),
        ("let a=array_with([1],0,@true);", "array replacement type mismatch"),
        ("let a=array_with([1],0@);", "expected replacement element"),
        ("let a=array_set([true],0,@0);", "array replacement type mismatch"),
        ("let a=array_set(@[1,2,3,4,5,6,7,8],0,9);", "array_set result supports at most 7 elements"),
        ("let a=array_set([1],@true,2);", "array index must be u64"),
        ("let a=array_set([1],0@);", "expected replacement element"),
        ("let a:result<@[u64;8],u64>=ok([1]);", "invalid result payload type"),
        ("let a=[0];let b=a.@OarrayItem0;", "Oarray prefix is reserved"),
        ("let @OarrayBase=0;", "Oarray prefix is reserved"),
        ("let a=[@put_cell(0,1)];", "missing effect"),
        ("let a:[i64;@0]=[-1];", "array length must be 1..8"),
        ("let a:[i64;@9]=[-1];", "array length must be 1..8"),
        ("let a=[-@9223372036854775809];", "i64 literal out of range"),
        ("let a=[-@18446744073709551616];", "integer overflow"),
        ("let a=[-1,@9223372036854775808];", "i64 literal out of range"),
        ("let a=[0,@9223372036854775808,-1];", "i64 literal out of range"),
        ("let a:[i64;1]=[@18446744073709551615];", "i64 literal out of range"),
        ("let a:[i64;1]=[9223372036854775807 @+ 1];", "possible i64 overflow"),
        ("let a=[-9223372036854775808 @- 1];", "possible i64 overflow"),
        ("let a=[@-(-9223372036854775808)];", "possible i64 overflow"),
        ("let a=[-1,@true];", "mixed array element types"),
        ("let n=1;let a=[n,@-1];", "mixed array element types"),
        ("let n=1;let a=[-1,@n];", "mixed array element types"),
        ("let a=[1+2,@-1];", "mixed array element types"),
        ("let a:[u64;1]=[-0]@;", "binding type mismatch"),
        ("let n=0;let a:[i64;1]=[n]@;", "binding type mismatch"),
        ("let a=[-1][@-1];", "array index must be u64"),
        ("let a=[-1][@1];", "array index out of bounds"),
        ("let a=[-1];let b=a[18446744073709551615 @+ 1];", "possible addition overflow"),
        ("let i=1;let a=[-1];let b=a[@i];", "array index out of bounds"),
        ("let a=[-1];let b=a;b[0] @= 1;", immutable),
        ("let i=0;let a=[-1];a[i] @= 1;", immutable),
        ("let a=[-1];a[[0][0]] @= -2;", immutable),
        ("let a=array_get([-1],@-1);", "array index must be u64"),
        ("let i:i64=0;let a=array_set([-1],@i,2);", "array index must be u64"),
        ("let a=array_with([-1],@-1,0);", "array index must be u64"),
        ("let a=array_with([-1],0,@9223372036854775808);", "i64 literal out of range"),
        ("let a=array_set([-1],0,-@9223372036854775809);", "i64 literal out of range"),
        ("let a=array_set(@[-1,2,3,4,5,6,7,8],0,9);", "array_set result supports at most 7 elements"),
        ("let a=array_set([1],0,@-1);", "array replacement type mismatch"),
        ("let n=1;let a=array_with([-1],0,@n);", "array replacement type mismatch"),
        ("let a=array_set([-1],0,@true);", "array replacement type mismatch"),
        ("let a:result<[i64;1],u64>=array_get([-1],0)@;", "binding type mismatch"),
        ("let a:result<i64,u64>=array_set([-1],0,1)@;", "binding type mismatch"),
        ("let a:result<i64,u64>=array_get([true],0)@;", "binding type mismatch"),
        ("let a:result<i64,u64>=ok(@9223372036854775808);", "i64 literal out of range"),
        ("let n=1;let a:result<i64,u64>=ok(@n);", "result payload type mismatch"),
        ("let a:result<@i64,bool>=ok(-1);", "invalid result payload type"),
        ("let a:result<@i64,u8>=ok(-1);", "invalid result payload type"),
        ("let a:result<u64,@i64>=err(-1);", "invalid result payload type"),
        ("let a:result<@i64[-5..=5],u64>=ok(-1);", "invalid result payload type"),
        ("let a:result<@[i64;8],u64>=err(0);", "invalid result payload type"),
        ("let a:option<@i64>=some(-1);", "invalid option payload type"),
        ("let x=@OarraySigned(-1);", "Oarray prefix is reserved"),
        ("let a=[-1];let x=a[0] @+ 1;", "possible i64 overflow"),
        ("let a=[-1];if a[0]<0 {};let n=a[0] @+ 1;", "possible i64 overflow"),
        ("let a=[-1,2];if a[0]<0 {let n=a[1] @+ 1;}", "possible i64 overflow"),
        ("let a=[-1];let b=a;if a[0]<0 {let n=b[0] @+ 1;}", "possible i64 overflow"),
        ("let a=[-1];if a[0]<0 && true {let n=a[0] @+ 1;}", "possible i64 overflow"),
        ("let a=[-1];if 0>a[0]+0 {let n=a[0] @+ 1;}", "possible i64 overflow"),
        ("match array_get([-1],0){ok(v){let x=v @- 1;} err(i){}}", "possible i64 overflow"),
    ]
    failures = [
        ("@use other; fn main()->unit{}", "oarray requires a single program without imports"),
        ("fn @array_get()->unit{} fn main()->unit{}", "reserved array operation"),
        ("record @OarrayU1(x:u64);fn main()->unit{}", "Oarray prefix is reserved"),
        ("fn main()->unit{let a=[1,2];let b=a.@unknown;}", "unknown field"),
        ("fn main()->unit{let a=[1];let b=[1,2];let c=if true{a}else{b}@;}", "branches have different types"),
        ("fn main()->unit{let a=array_get([1],0);match a{ok(v){}@}}", "missing match arm"),
        ("fn main()->unit{array_get([0],0);@}", "unused expression"),
        ("fn main()->unit{let a=1;let b=1/a;let c=1@/[a][0];}", "possible division by zero"),
        ("fn main()->unit{let a=fold i in range(2) with s=[1]{[true]}@;}", "fold type changed"),
        ("fn f(a:[u64;3])->unit{}fn main()->unit{@f([1,2])}", "record argument mismatch"),
        ("fn @f()->[u64;2]{[false,false]}fn main()->unit{}", "return type mismatch"),
        ("fn main()->unit{for i in range(1){let a=[1,if true{@break;1}else{1}];}}",
         "loop control with pending operands"),
        ("fn main()->unit{let x=[0];}@\0", "invalid or oversized source"),
        ('fn main()->unit{let x=[@"];}', "unterminated string"),
        ("fn f()->[u64;1]{[0]}@", "missing main"),
        ("const U:u64=1;fn main()->unit{let a=[U,@-1];}", "mixed array element types"),
        ("fn f(x:[i64;1])->unit{}fn main()->unit{let a=[1];@f(a)}", "record argument mismatch"),
        ("fn f(x:[i64;1])->unit{}fn main()->unit{f([@9223372036854775808])}", "i64 literal out of range"),
        ("fn f()->result<i64,u64>{ok(@false)}fn main()->unit{}", "result payload type mismatch"),
    ]
    mutations = [
        ("old + 1", "old @- 1", "possible i64 overflow"),
        ("old - 1", "old @+ 1", "possible i64 overflow"),
        ("readings, channel, next", "readings, channel, @channel", "array replacement type mismatch"),
        ("array_get(updated, channel)", "array_get(updated, @old)", "array index must be u64"),
        ("original, 0, -4", "original, @COUNT, -4", "array index out of bounds"),
        ("original, 0, -4", "original, 0, @false", "array replacement type mismatch"),
        ("calibrated[COUNT - 1]", "calibrated[@COUNT]", "array index out of bounds"),
        ("print(original[0]);", "original[0] @= -4;", immutable),
        ("-9223372036854775808", "-@9223372036854775809", "i64 literal out of range"),
        ("9223372036854775807", "@9223372036854775808", "i64 literal out of range"),
    ]
    prefix = "// UTF-8 π\r\nfn main()->unit{"
    for snippet, message in shared:
        refused(prefix + snippet + "}", message, shared=True)
    for snippet, message in cases:
        refused(prefix + snippet + "}", message)
    failures.extend(constant_rejections(constant, immutable))
    failures.extend(alias_rejections(constant))
    failures.extend(option_rejections(constant, immutable))
    failures.extend(record_rejections(constant, immutable))
    for snippet, message in failures:
        refused(snippet, message)
    for old, new, message in mutations:
        assert SIGNED.count(old.encode()) == 1, old
        refused(SIGNED.decode().replace(old, new), message)
    return len(shared) + len(cases) + len(failures) + len(mutations)


def limits():
    assert b"Usage: oarray" in lower(b"", args=("--help",))
    assert b"usage: oarray" in lower(b"", 2, args=("bad",))
    for limit, literal in [(231, "[-1]"), (216, "[some(0)]")]:
        records = "".join(f"record R{i}(v:u64);" for i in range(limit))
        main = f"fn main()->unit{{let a={literal};let r=array_get(a,0);}}"
        assert lower((records + main).encode())
        refused(records + f"record @R{limit}(v:u64);" + main, "too many records")
    # The last two slots hold an enum being parsed and its array payload.
    # Repeated references to the same shape must not consume another slot.
    prefix = "".join(f"record R{i}(v:u64);" for i in range(229))
    enum = "enum E{A([R0;1]),B([R0;1])}"
    main = "fn main()->unit{let a:[R0;1]=[R0(42)];let v=a[0];}"
    assert lower((prefix + enum + main).encode()).count(b"record OarrayR") == 1
    refused(prefix + enum + "record @More(v:u64);" + main, "too many records")
    refused(prefix + "record More(v:u64);enum E{A(@[R0;1])}" + main, "too many records")
    refused(prefix + enum + "fn main()->unit{let b=@[R1(1)];}", "too many records")
    # Force shape IDs past the original six-bit edit field, with many
    # layout-identical types and a projection of the last array.
    prefix = "".join(f"record R{i}(v:u64);" for i in range(115))
    fns = "".join(f"fn get{i}(a:[R{i};1])->R{i}{{a[0]}}" for i in range(115))
    output = lower((prefix + fns + "fn main()->unit{let v=get114([R114(42)]);}").encode())
    assert output.count(b"record OarrayR") == output.count(b"fn OarrayReadR") == 115
    assert b"OarrayReadR1_R114_0(a)" in output
    assert b"oarray input exceeds 262144 tokens" in lower(b"(" * 262145, 2)
    # Exactly 8192 nominal parameters fit the discovery pass. Only the
    # emitted update helper needs another one. Check the second gate too.
    params = ",".join(f"a{i}:R" for i in range(16))
    full = "record R(x:u64);" + "".join(f"fn f{i}({params})->unit{{}}" for i in range(512))
    assert lower((full + "fn main()->unit{let a=[1];}").encode())
    error = lower((full + "fn main()->unit{let a=array_with([1],0,2);}").encode(), 2)
    assert error.startswith(b"lowered Oil: too many indexed parameters (limit 8192)"), error
    limit = 4194304
    plain = b"fn main()->unit{}//".ljust(limit, b" ")
    assert lower(plain) == plain
    assert b"invalid or oversized source" in lower(plain + b" ", 2)
    source = b"fn main()->unit{let a=[true];}//".ljust(limit, b" ")
    assert b"oarray output exceeds 4 MiB" in lower(source, 2)


applications()
shared_reads()
signed_arrays()
option_arrays()
record_arrays()
record_matrix()
matrix()
pairs = constant_operators()
index_aliases()
constant_limits()
count = rejections()
limits()
print("Native and lowered frame, 36 u64 slots and nested checked reads matched on " + ", ".join(RUNNERS))
print(f"oarray passed 25 programs, 138 scalar/option and 56 record slots, {pairs} constant expressions, "
      f"{count} rejections and limit checks")
if EMULATOR:
    print("Both Linux targets executed. Both seeds produced identical images per target.")
