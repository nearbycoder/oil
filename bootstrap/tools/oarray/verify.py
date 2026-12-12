"""Run both lowerers, check the resulting plain Oil, then build and run it."""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "../../tests/targets"))
from check_elf import check_elf


MAX = 2**64 - 1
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


def program(name, source, expected):
    output = lower(source)
    file = TMP / (name + ".oil")
    file.write_bytes(output)
    images = {}
    for host, runner in RUNNERS.items():
        compiler = [*runner, f"../../seeds/oil-{host}"]
        assert not run([*compiler, "check", file])
        for target in (HOST, OTHER):
            exe = TMP / f"{name}-{host}-{target}"
            assert not run([*compiler, "build", file, "-o", exe, "--target", target])
            data = exe.read_bytes()
            check_elf(data, target)
            assert images.setdefault(target, data) == data, (name, target)
            if host == target:
                actual = run([*runner, exe])
                assert actual == expected, (name, host, actual[:300], expected[:300])
    return output


def matrix():
    """All 72 slots. Compare whole arrays to a separate copy after each edit."""
    functions, calls, lines = [], [], []
    for ty in ("u64", "bool"):
        for n in range(1, 9):
            tag = ty + str(n)
            base = [MAX - i if ty == "u64" else i % 2 == 0 for i in range(n)]
            literal = ", ".join(str(x).lower() for x in base)
            new = "i" if ty == "u64" else "i % 2 == 1"
            show = f"dump{tag}"
            scalar = "number" if ty == "u64" else "flag"
            projections = " ".join(f"{scalar}(v[{i}]);" for i in range(n))
            functions.append(f"fn {show}(v: [{ty}; {n}])->unit needs{{stdout}}{{{projections}}}")
            body = [f"let a: [{ty}; {n}] = [{literal},];"]
            for i in range(n):
                val = i if ty == "u64" else not base[i]
                body.append(f"{show}(array_with(a, {i}, {str(val).lower()}));")
                lines.extend([*base[:i], val, *base[i + 1:]])
            body.append(f"for i in range({n+1}) {{")
            body.append(f"match array_get(a,i) {{ ok(x) {{ {scalar}(x) }} err(k) {{ miss(k) }} }};")
            if n < 8:
                body.append(f"match array_set(a,i,{new}) {{ ok(b) {{ {show}(b) }} err(k) {{ miss(k) }} }};")
            body.append("};")
            for i in range(n + 1):
                lines.append(base[i] if i < n else f"miss {i}")
                if n < 8:
                    if i < n:
                        val = i if ty == "u64" else not base[i]
                        lines.extend([*base[:i], val, *base[i + 1:]])
                    else:
                        lines.append(f"miss {i}")
            body.append(f"match array_get(a,{MAX}) {{ ok(x) {{ {scalar}(x) }} err(k) {{ miss(k) }} }};")
            lines.append(f"miss {MAX}")
            if n < 8:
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
        *functions, "fn main()->unit needs{stdout}{", *calls, "}",
    ])
    expected = "".join(f"{int(x) if isinstance(x, bool) else x}\n" for x in lines)
    output = program("matrix", source.encode(), expected.encode())
    assert output.count(b"record Oarray") == 16
    assert output.count(b"fn OarrayWith") == 72
    assert output.count(b"fn OarrayGet") == 16
    assert output.count(b"fn OarraySet") == 14
    assert b"native" not in output and b"cell(" not in output and b"slice" not in output


def applications():
    # Surface syntax is deliberately absent from the checked-in seeds.
    for host, runner in RUNNERS.items():
        run([*runner, f"../../seeds/oil-{host}", "check", "example.oil"], status=2)
    out = program("channels", Path("example.oil").read_bytes(),
                  b"11 15 0 2\n11 15 65 2\ninvalid channel 4\n")
    assert out.count(b"record Oarray") == 3
    assert out.count(b"fn Oarray") == 5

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


def rejections():
    # An @ marks the exact diagnostic byte, before any text is rewritten.
    cases = [
        ("let a:[u64; @0]=[0];", "array length must be 1..8"),
        ("let a:[bool; @9]=[false];", "array length must be 1..8"),
        ("let a:[u64; @18446744073709551615]=[1];", "array length must be 1..8"),
        ("let a:[@u8; 2]=[1,2];", "array element type must be u64 or bool"),
        ("let a:[@[u64;1]; 1]=[[1]];", "array element type must be u64 or bool"),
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
        ("let a=[@[1]];", "array elements must be u64 or bool"),
        ('let a=[@"bytes"];', "array elements must be u64 or bool"),
        ("let a=[@array_get([0], 0)];", "array elements must be u64 or bool"),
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
        ("let i=0;let v=[0][@i];", "expected constant array index"),
        ("let a=[true];a[0] @= false;", "arrays are immutable"),
        ("let a=array_with([1], @1, 0);", "array index out of bounds"),
        ("let i=0;let a=array_with([1],@i,0);", "expected constant array index"),
        ("let a=array_with([1], @put_cell(0,0), 0);", "expected constant array index"),
        ("let a=array_with([1],0,@true);", "array replacement type mismatch"),
        ("let a=array_with([1],0@);", "expected replacement element"),
        ("let a=array_set([true],0,@0);", "array replacement type mismatch"),
        ("let a=array_set(@[1,2,3,4,5,6,7,8],0,9);", "array_set result supports at most 7 elements"),
        ("let a=array_set([1],@true,2);", "array index must be u64"),
        ("let a=array_set([1],0@);", "expected replacement element"),
        ("let a=array_get(@);", "expected an array argument"),
        ("let a=array_get([0]@);", "expected array index argument"),
        ("let a=array_get(@true,1);", "expected an array"),
        ("let a=array_get([0],@false);", "array index must be u64"),
        ("let a=array_get([0],1,@2);", "expected ) after array operation"),
        ("let a:u64=array_get([0],0)@;", "binding type mismatch"),
        ("let a=array_get([0],0)@[0];", "expected an array"),
        ("let a:result<@[u64;8],u64>=ok([1]);", "invalid result payload type"),
        ("let a=[0];let b=a.@OarrayItem0;", "Oarray prefix is reserved"),
        ("let @OarrayBase=0;", "Oarray prefix is reserved"),
        ("let a=[@put_cell(0,1)];", "missing effect"),
    ]
    failures = [
        ("use other; fn main()->unit{}", "oarray requires a single program"),
        ("fn array_get()->unit{} fn main()->unit{}", "reserved array operation"),
        ("record OarrayU1(x:u64);fn main()->unit{}", "Oarray prefix is reserved"),
        ("fn main()->unit{let a=[1,2];let b=a.unknown;}", "unknown field"),
        ("fn main()->unit{let a=[1];let b=[1,2];let c=if true{a}else{b};}", "branches have different types"),
        ("fn main()->unit{let a=array_get([1],0);match a{ok(v){}}}", "missing match arm"),
        ("fn main()->unit{array_get([0],0);}", "unused expression"),
        ("fn main()->unit{let a=1;let b=1/a;let c=1/[a][0];}", "possible division by zero"),
        ("fn main()->unit{let a=fold i in range(2) with s=[1]{[true]};}", "fold type changed"),
        ("fn f(a:[u64;3])->unit{}fn main()->unit{f([1,2])}", "record argument mismatch"),
        ("fn f()->[u64;2]{[false,false]}fn main()->unit{}", "return type mismatch"),
        ("fn main()->unit{for i in range(1){let a=[1,if true{break;1}else{1}];}}",
         "loop control with pending operands"),
        ("fn main()->unit{let x=[0];}\0", "invalid or oversized source"),
        ('fn main()->unit{let x=["];}', "unterminated string"),
        ("fn f()->[u64;1]{[0]}", "missing main"),
    ]
    for snippet, message in cases:
        source = ("// UTF-8 π\r\nfn main()->unit{" + snippet + "}").encode()
        at = source.index(b"@")
        stderr = lower(source.replace(b"@", b""), 2)
        assert stderr.startswith(message.encode()) and stderr.endswith(f" {at}\n".encode()), (
            snippet, at, message, stderr)
    for snippet, message in failures:
        stderr = lower(snippet.encode(), 2)
        assert stderr.startswith(message.encode()), (snippet, message, stderr)
    return len(cases) + len(failures)


def limits():
    assert b"Usage: oarray" in lower(b"", args=("--help",))
    assert b"usage: oarray" in lower(b"", 2, args=("bad",))
    assert b"too many records" in lower(
        b"".join(f"record R{i}(v:u64);".encode() for i in range(241)) + b"fn main()->unit{}", 2)
    assert b"oarray input exceeds 262144 tokens" in lower(b"(" * 262145, 2)
    # Exactly 8192 nominal parameters fit the discovery pass. Only the
    # emitted update helper needs another one. Check the second gate too.
    params = ",".join(f"a{i}:R" for i in range(16))
    full = "record R(x:u64);" + "".join(f"fn f{i}({params})->unit{{}}" for i in range(512))
    assert lower((full + "fn main()->unit{let a=[1];}").encode())
    error = lower((full + "fn main()->unit{let a=array_with([1],0,2);}").encode(), 2)
    assert error.startswith(b"lowered Oil: too many record parameters or typed results"), error
    limit = 4194304
    plain = b"fn main()->unit{}//".ljust(limit, b" ")
    assert lower(plain) == plain
    assert b"invalid or oversized source" in lower(plain + b" ", 2)
    source = b"fn main()->unit{let a=[true];}//".ljust(limit, b" ")
    assert b"oarray output exceeds 4 MiB" in lower(source, 2)


applications()
matrix()
count = rejections()
limits()
print(f"oarray passed 5 programs, all 72 slots, {count} rejections and limit checks")
if EMULATOR:
    print("Both Linux targets executed. Both seeds produced identical images per target.")
