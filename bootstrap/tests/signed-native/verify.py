"""Check native i64 code and diagnostics against Python's unbounded integers."""
import itertools
import json
import operator
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, check, hosts

MIN, MAX = -(1 << 63), (1 << 63) - 1
OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
       "==": operator.eq, "!=": operator.ne}
OVERFLOW = "possible i64 overflow"
ZERO = "possible division by zero"


def run(command, status=0):
    p = subprocess.run(command, capture_output=True, timeout=30)
    assert p.returncode == status and not p.stderr, p
    return p.stdout


def decimal_lines(values):
    return "".join(f"{n}\n" for n in values).encode()


def arithmetic():
    rng = random.Random(742)
    edges = [MIN, MIN + 1, -(1 << 32), -3037000500, -3037000499, -3, -1, 0,
             1, 2, 3, 3037000499, 3037000500, 1 << 32, MAX - 1, MAX]
    pairs = list(itertools.product(edges, repeat=2))
    pairs.extend((rng.randint(MIN, MAX), rng.randint(MIN, MAX)) for _ in range(96))
    functions, calls, values, rejected = [], [], [], []
    for i, (a, b) in enumerate(pairs):
        args = f"(x:i64[{a}..={a}],y:i64[{b}..={b}])"
        functions.append(f"fn test{i}{args}->unit needs{{stdout}}{{")
        calls.append(f"test{i}({a},{b});")
        # Materialized booleans and direct branches exercise separate paths.
        for j, (op, compare) in enumerate(OPS.items()):
            functions.append(f"let v{j}=x{op}y;print(if v{j}{{1}}else{{0}});")
            functions.append(f"print(if x{op}{b}{{1}}else{{0}});")
            values.extend([int(compare(a, b))] * 2)
        results = {"+": a + b, "-": a - b, "*": a * b}
        if b:
            # No float round trip and no floor division of a negative number.
            q = (abs(a) // abs(b)) * (-1 if (a < 0) != (b < 0) else 1)
            results.update({"/": q, "%": a - q * b})
        for j, op in enumerate("+-*/%"):
            failure = None
            if op in "/%" and b == 0:
                failure = ZERO
            elif (op in "/%" and (a, b) == (MIN, -1)) or not MIN <= results[op] <= MAX:
                failure = OVERFLOW
            if failure:
                name = f"bad{len(rejected)}"
                rejected.append((f"fn {name}{args}->i64{{x@{op}y}}", failure))
            else:
                n = results[op]
                functions.append(f"let r{j}:i64[{n}..={n}]=x{op}y;print(r{j});")
                values.append(n)
        functions.append("}")
    source = "\n".join([*functions, "fn main()->unit needs{stdout}{", *calls, "}"])
    return source, decimal_lines(values), rejected


def guards():
    functions, calls, output = [], [], []
    for lo in (MIN, -3, MAX - 6):
        hi = lo + 6
        for n in range(lo, hi + 1):
            for symbol, compare in OPS.items():
                for reverse in (False, True):
                    name = f"g{len(functions)}"
                    cond = f"{n}{symbol}x" if reverse else f"x{symbol}{n}"
                    arms = {True: [], False: []}
                    for x in range(lo, hi + 1):
                        truth = compare(n, x) if reverse else compare(x, n)
                        arms[truth].append(x)
                        calls.append(f"print({name}({x}));")
                        output.append(int(truth))
                    bodies = []
                    for truth, values in arms.items():
                        proof = f"let p:i64[{min(values)}..={max(values)}]=x;" if values else ""
                        bodies.append("{" + proof + str(int(truth)) + "}")
                    functions.append(f"fn {name}(x:i64[{lo}..={hi}])->u64{{"
                                     f"if {cond}{bodies[0]}else{bodies[1]}}}")
    source = "\n".join([*functions, "fn main()->unit needs{stdout}{", *calls, "}"])
    return source, decimal_lines(output)


def capacity():
    # Fill both side tables. The last parameter uses the last entry in each.
    params = ",".join(f"p{i}:i64[{i-16}..={i-16}]" for i in range(16))
    return "\n".join(f"fn row{j}({params})->i64{{p15}}" for j in range(512))


def signed_cells():
    # Each word gets written through both APIs. Use Python for the signed
    # interpretation so an erroneous pair of inverse conversions cannot pass.
    rng = random.Random(410)
    pairs = [(i, n) for i, n in enumerate([MIN, -1, 0, 1, MAX])]
    pairs += [(rng.randrange(4194304), rng.randint(MIN, MAX)) for _ in range(32)]
    pairs += [(4194303, MIN), (4194303, MAX)]
    source = """\
fn round_trip(i:u64[0..=4194303], n:i64, raw:u64) -> unit needs{native,stdout} {
    print(put_cell_i64(i,n));
    print(cell(i));
    print(cell_i64(i));
    let changed=put_cell(i,raw);
    print(cell_i64(i))
}
fn index()->u8 needs{stdout}{print(11); 5}
fn payload()->i8 needs{stdout}{print(22); -7}
fn main()->unit needs{native,stdout}{
    print(cell_i64(0));
    let n:i8=put_cell_i64(index(),payload());
    print(n);
    print(cell_i64(5));
    let small:i8=put_cell_i64(0,if true{1-3}else{0});
    print(small);
    print(put_cell_i64(1,put_cell_i64(2,small*4)));
    print(cell_i64(2));
    let hi=packed_set(7,127);
    print(cell_i64(0));
"""
    values = [0, 11, 22, -7, -7, -2, -8, -8, MAX - 1]
    for i, n in pairs:
        bits = n % (1 << 64)
        source += f"    round_trip({i},{n},{bits ^ (1 << 63)});\n"
        values.extend([n, bits, n, bits - (1 << 63)])
    return source + "}\n", decimal_lines(values)


def programs():
    yield "cells", *signed_cells()
    coordinates = (HERE / "coordinates.oil").read_text()
    yield "coordinates", coordinates, b"-7\n-12\n"
    yield "turn-limit", coordinates.replace("put_cell_i64(1, 7)", f"put_cell_i64(1, {MIN})").replace(
        'print("coordinate out of range")', 'print(cell_i64(0)); print(cell_i64(1))'), decimal_lines([-12, MIN])
    yield "temperature", (HERE / "temperature.oil").read_text(), decimal_lines(
        [-15, 5, 20, -500, 500, MIN + 1, MAX - 1])
    yield "guards", *guards()
    args = ",".join(map(str, range(-16, 0)))
    yield "capacity", capacity() + f"fn main()->unit needs{{stdout}}{{print(row511({args}))}}", b"-1\n"
    yield "flow", """
        record Sample(n:i64, tag:u8);
        enum Data { Valid(Sample), Empty(bool) }
        fn main()->unit needs{native,stdout}{
            let low:i64=-9223372036854775808;
            let high:i64=9223372036854775807;
            print(low);print(high);print(-0000);print(low+high);
            print(if false{1}else{-2});print(if false{-2}else{1});
            print(if (low<high && 0>low) || false {high}else{low});
            let d:i64=if low>=0{5}else{-7};
            print(-(d+1)*2);print(-(-7));print(2--4);
            print(fold i in range(4) with a=-2{if a<3{a+1}else{a}});
            print(span(low));print(span(high));print(span(0));
            let sample=Sample(8,0);
            print(read(Data.Valid(Sample(n:-7,..sample))));
            print(read(Data.Valid(sample)));
            print(read(Data.Empty(false)));
            print(steps(-12));print(steps(1));
            print(mixed(7,-8,sample,true,4));
            let start=capture_begin(0,23);
            write(low);print(-1);
            match capture_end(){ok(n){let sent=write_cells(0,n);} err(e){print(e)}};
            print(18446744073709551615)
        }
        fn span(x:i64)->i64 {
            if -9223372036854775808 == x {0} else {-x}
        }
        fn read(data:Data)->i64{
            match data {
                Data.Valid(s) if -1 >= s.n { s.n+1 }
                Data.Valid(s) { s.n }
                Data.Empty(flag) { 0 }
            }
        }
        fn steps(x:i64)->i64 needs{stdout} {
            while x < -1 { print(x+1); break };
            if x>=1 { 100/x } else { 0 }
        }
        fn mixed(a:u8,x:i64[-10..=10],s:Sample,b:bool,y:i64[1..=10])->i64[-10..=10]{
            if a==s.tag || !b { y } else { x / y }
        }
    """, decimal_lines([MIN, MAX, 0, -1, -2, 1, MAX, 12, 7, 6, 2, 0, -MAX, 0,
                        -6, 8, 0, -11, 0, 100, -2, f"{MIN}-1", 2**64 - 1])
    yield "intervals", """
        fn metric(x:i64[-3..=5], y:i64[-7..=-2])->unit needs{stdout}{
            let a:i64[-10..=3]=x+y;
            let b:i64[-1..=12]=x-y;
            let c:i64[-35..=21]=x*y;
            let d:i64[-2..=1]=x/y;
            let e:i64[-3..=5]=x%y;
            print(a);print(b);print(c);print(d);print(e)
        }
        fn main()->unit needs{stdout}{metric(-3,-2);metric(5,-7)}
    """, decimal_lines([-5, -1, 6, 1, -1, -2, 12, -35, 0, 5])


def failures():
    # @ is the expected byte, after removing that marker.
    literal = "i64 literal out of range"
    for expr in ["cell_i64(-1)", "put_cell_i64(-1,0)", "put_cell_i64(0,true)", "put_cell_i64(0,cell(1))"]:
        yield f"fn f()->i64 needs{{native}}{{@{expr}}}", "invalid arguments"
    yield f"fn f()->i64 needs{{native}}{{put_cell_i64(0,@{MAX+1})}}", literal
    yield "fn f()->i64 needs{native}{put_cell_i64(0,cell_i64(1)@+1)}", OVERFLOW
    yield "fn f()->i64 needs{native}{@-cell_i64(0)}", OVERFLOW
    yield "fn f()->i64 needs{native}{cell_i64(1)@/cell_i64(2)}", ZERO
    yield "fn @f()->i8 needs{native}{let x=put_cell_i64(0,12);cell_i64(0)}", "return outside declared range"
    yield "fn @f()->i8 needs{native}{put_cell_i64(0,128)}", "return outside declared range"
    yield f"fn f()->i64{{@{MAX+1}}}", literal
    yield f"fn f()->i64{{-@{-MIN+1}}}", literal
    yield f"fn f(x:i64)->bool{{@{MAX+1}<x}}", literal
    yield f"fn f(x:i64)->bool{{x<=@{MAX+1}}}", literal
    yield f"fn f(x:i64[-@{-MIN+1}..=0])->i64{{x}}", literal
    yield f"fn f(x:i64[0..=@{MAX+1}])->i64{{x}}", literal
    yield f"fn f(b:bool)->unit{{let x=if b{{@{MAX+1}}}else{{-1}};}}", literal
    yield "fn f(x:i64[0..=@-1])->i64{x}", "empty integer range"
    yield f"fn f()->i64{{({MAX}@+1)-1}}", OVERFLOW
    yield f"fn f()->i64{{({MIN}@-1)+1}}", OVERFLOW
    yield f"fn f()->i64{{@-({MIN})}}", OVERFLOW
    yield f"fn f()->i64{{{MIN}@*-1}}", OVERFLOW
    yield "fn f(x:i64)->i64{@-x}", OVERFLOW
    yield "fn f(x:i64)->i64{x@+1}", OVERFLOW
    yield "fn f(x:i64)->i64{x@-1}", OVERFLOW
    yield "fn f(x:i64)->i64{if x<0{x+1}else{x@+1}}", OVERFLOW
    yield "fn f(x:i64)->i64{if x>0{let n=x-1;};x@-1}", OVERFLOW
    yield "fn f(x:i64)->i64{if x<0 || true{x@+1}else{x}}", OVERFLOW
    yield "fn f(x:i64)->i64{if x/2<0{x@-1}else{x}}", OVERFLOW
    yield f"fn f(b:bool)->i64{{let x=if b{{{MIN}}}else{{0}};x@-1}}", OVERFLOW
    yield f"fn f(b:bool)->i64{{let x=if b{{{MAX}}}else{{-1}};x@+1}}", OVERFLOW
    yield "fn f()->i64{fold i in range(1) with x=-1{x@+1}}", OVERFLOW
    yield "fn f(x:i64[-2..=1],y:i64[-1..=5000000000000000000])->i64{x@*y}", OVERFLOW
    yield "fn f(x:i64[-5000000000000000000..=2],y:i64[-2..=1])->i64{x@*y}", OVERFLOW
    for op in "/%":
        yield f"fn f()->i64{{{MIN}@{op}-1}}", OVERFLOW
        yield f"fn f(x:i64,y:i64[-20..=-1])->i64{{x@{op}y}}", OVERFLOW
        yield f"fn f(x:i64)->i64{{x@{op}-0}}", ZERO
        yield f"fn f(x:i64[-3..=3])->i64{{-7@{op}x}}", ZERO
    for op in "&|^":
        yield f"fn f(x:i64)->i64{{x@{op}1}}", "unsupported i64 operator"
    yield "fn f(x:u64)->i64{@-x}", "negation expects i64"
    yield "fn f(x:u64)->i64{x+-1@}", "operator type mismatch"
    yield "fn f(x:i64,y:u8)->bool{x<y@}", "operator type mismatch"
    yield "fn f(x:i64)->bool{1+1<x@}", "operator type mismatch"
    yield "const C:u64=0;fn f(x:i64)->bool{C<x@}", "operator type mismatch"
    yield "fn f()->unit{let n:u64=-0@;}", "binding type mismatch"
    yield "fn @f(x:u64)->i64{x}", "return type mismatch"
    yield "fn @f()->u64{-1}", "return type mismatch"
    yield "fn f()->unit{let x=1; take(@x)}fn take(x:i64)->unit{}", "expected i64 argument"
    yield "fn f()->unit{@take(-1)}fn take(x:u64)->unit{}", "invalid arguments"
    yield "fn f()->i64{@wrap_add(-1,1)}", "invalid arguments"
    yield "fn f()->unit{let @x:i64[-3..=1]=-4;}", "binding outside declared range"
    yield "fn @f(b:bool)->i64[0..=9]{if b{0}else{-1}}", "return outside declared range"
    yield "fn f()->unit{take(1,@-3)}fn take(a:u8,x:i64[-2..=2])->unit{}", "argument outside declared range"
    yield "fn f()->unit{take(-1,@256)}fn take(x:i64,a:u8)->unit{}", "argument outside declared range"
    yield "record R(x:i64[-1..=0]);fn f()->R{R(@1)}", "field outside declared range"
    yield "record R(x:i64);fn f(x:R)->i64{if x.x<0{let a=x.x+1;};x.x@+1}", OVERFLOW
    yield "fn f()->unit{@print(-1)}", "missing effect"
    yield "const X:@i64=-1;", "expected u64 constant"
    yield "fn f()->result<@i64,u64>{ok(-1)}", "invalid result payload type"
    yield "fn f()->option<@i64>{some(-1)}", "invalid option payload type"
    yield "enum E{A(@i64)}", "invalid variant payload type"
    yield "fn id<T>(x:T)->T{x}fn f()->i64{id(@-1)}", "invalid type argument"
    yield "fn f(g:fn(@i64)->bool)->unit{}", "expected unrestricted callback scalar"
    yield "export fn f(x:i64@)->u64{0}", "export requires scalar parameters"
    yield "export fn f()->i64@{0}", "export requires scalar return"
    yield capacity() + "fn extra(x:i64@)->i64{x}", "too many indexed parameters (limit 8192)"
    yield capacity() + "fn extra()->i64[0..=1]@{0}", "too many signature ranges"


def cell_checks(compiler, tmp, host, runner):
    path = tmp / "cell-check.oil"
    helper = "fn save(i:u64,x:i64)->i64 needs{native}{put_cell_i64(i,x)}"
    prefix = helper + "fn main()->unit needs{native}{borrow src=packed_slice(7,2); let n="
    tail = ";match slice_get(src,1){ok(byte){} err(e){}}}"
    for expr in ["cell_i64(1)", "put_cell_i64(2,-1)", "save(2,-1)"]:
        path.write_text(prefix + expr + tail)
        run([*compiler, "check", "--json", "--checked", path])
    for expr, message in [
        ("put_cell_i64(0,-1)", "write overlaps borrowed slice"),
        ("put_cell_i64(1,-1)", "write overlaps borrowed slice"),
        ("save(1,-1)", "write overlaps borrowed slice"),
        ("put_cell_i64(cell(0),-1)", "cannot prove write disjoint from borrowed slice"),
        ("save(cell(0),-1)", "cannot prove helper write disjoint from borrowed slice"),
    ]:
        path.write_text(prefix + expr + tail)
        issue, = json.loads(run([*compiler, "check", "--json", "--checked", path], 2))["diagnostics"]
        assert (issue["message"], issue["byte"]) == (message, len(prefix)), issue
    for i in (4194304, 1 << 32, (1 << 64) - 1):
        for op in (f"cell_i64({i})", f"put_cell_i64({i},-1)"):
            path.write_text("fn main()->unit needs{native}{let n=" + op + ";}")
            dest = tmp / f"bad-slot-{host}-{op}"
            run([*compiler, "build", "--checked", path, "-o", dest])
            assert not run([*runner, dest], 2)


def integration(compiler, tmp, host, targets, runner):
    # Signed arm inference and the pending-result masks need distinct
    # continuation slots. Check both guard exits and the full-width join.
    path = tmp / "checked.oil"
    source = """\
record Entry(delta:i64);
enum Choice { Value(Entry), Missing(bool) }
fn read(r:result)->unit { match r { ok(n){} err(e){} } }
fn score(c:Choice, r:result)->i64 {
    match c {
        Choice.Value(v) if v.delta < 0 { read(r); v.delta + 1 }
        _ { read(r); 0 }
    }
}
fn pick(flag:bool)->i64[-2..=1] {
    let n=if flag { 1 } else { -2 };
    n
}
fn keep(x:i64,flag:bool)->i64 {
    if flag { x } else { -2 }
}
fn scaled(x:i64[-4..=4])->i64[-4..=4] needs{stdout} {
    print(x); x
}
fn separate(borrow src:slice,step:i64[-1..=1],dest:slice)->i64 {step}
fn main()->unit needs{stdout} {
    print(score(Choice.Value(Entry(-5)), ok(1)));
    print(score(Choice.Value(Entry(2)), err(2)));
    print(score(Choice.Missing(false), err(3)));
    print(pick(true)); print(pick(false));
    print(keep(-9223372036854775808,true));
    print(scaled(-4) * 9 + scaled(2));
    let a=packed_slice(0,1); let b=packed_slice(1,1);
    print(separate(a, -1, b))
}
"""
    path.write_text(source)
    flags = ["--must-use", "--strict-borrows"]
    run([*compiler, "check", "--json", *flags, path])
    for target in targets:
        plain = tmp / f"plain-{host}-{target}"
        strict = tmp / f"checked-{host}-{target}"
        build(compiler, path, plain, target)
        run([*compiler, "build", *flags, path, "-o", strict, "--target", target])
        assert plain.read_bytes() == strict.read_bytes()
        if host == target:
            assert run([*runner, strict]) == decimal_lines([-4, 0, 0, 1, -2, MIN, -4, 2, -34, -1])

    for old, new, code, at in [
        ("read(r); v.delta", "v.delta", "discarded-result", "r:result)->i64"),
        ("read(r); 0", "0", "discarded-result", "r:result)->i64"),
        ("separate(a, -1, b)", "separate(a, -1, a)", "check", "separate(a,"),
        ("flag:bool)->i64 {", "flag:bool)->i64[-2..=0] {", "range", "keep("),
    ]:
        assert source.count(old) == 1
        bad = source.replace(old, new)
        path.write_text(bad)
        if code != "range":
            check(compiler, path)
        issue, = json.loads(run([*compiler, "check", "--json", *flags, path], 2))["diagnostics"]
        assert (issue["code"], issue["byte"]) == (code, bad.index(at)), issue
        dest, mapping = tmp / "refused", tmp / "refused.map"
        p = subprocess.run([*compiler, "build", *flags, "--map", mapping, path, "-o", dest],
                           capture_output=True, timeout=15)
        assert p.returncode == 2 and issue["message"].encode() in p.stderr, p
        assert not dest.exists() and not mapping.exists()


def diagnostics(compiler, tmp, generated):
    path = tmp / "bad.oil"
    for count, (marked, message) in enumerate(failures(), 1):
        path.write_text(marked.replace("@", "") + " fn main()->unit{}")
        issue, = json.loads(run([*compiler, "check", "--json", path], 2))["diagnostics"]
        assert (issue["message"], issue["byte"]) == (message, marked.index("@")), (marked[-120:], issue)
        if message in (OVERFLOW, ZERO) or message.endswith("range"):
            assert issue["code"] == "range", issue
        for target in ("linux-x64", "linux-arm64"):
            build(compiler, path, tmp / "invalid", target, message)
    # Use --all to check the invalid part of the numeric matrix in batches.
    for start in range(0, len(generated), 32):
        source, expected = "", []
        for marked, message in generated[start:start+32]:
            expected.append(("range", message, len(source) + marked.index("@")))
            source += marked.replace("@", "") + "\n"
        path.write_text(source + "fn main()->unit{}")
        issues = json.loads(run([*compiler, "check", "--json", "--all", path], 2))["diagnostics"]
        assert [(d["code"], d["message"], d["byte"]) for d in issues] == expected, issues
    for actual, formal in [("u64", "i64"), ("i64", "u64")]:
        path.write_text(f"fn f(x:{formal})->unit{{}}fn main()->unit{{let y:{actual}=1;f(y)}}")
        issue, = json.loads(run([*compiler, "check", "--json", "--detail", path], 2))["diagnostics"]
        assert (issue["expectedType"], issue["actualType"]) == (formal, actual), issue
    return count


def verify(tmp, stages):
    runners, targets = hosts()
    if stages is None:
        stages = tmp
        for target in targets:
            for i, (host, runner) in enumerate(runners.items()):
                dest = tmp / (f"seed-{host}-{target}" if i else f"oil-{target}")
                build([*runner, BOOT / "seeds" / f"oil-{host}"], BOOT / "oil.oil", dest, target)
                assert dest.read_bytes() == (stages / f"oil-{target}").read_bytes()
    source, expected, rejected = arithmetic()
    cases = [*programs(), ("arithmetic", source, expected)]
    images = {}
    for host, runner in runners.items():
        compiler = [*runner, stages / f"oil-{host}"]
        for label, program, output in cases:
            path = tmp / f"{label}.oil"
            path.write_text(program)
            check(compiler, path)
            for target in targets:
                dest = tmp / f"{label}-{host}-{target}"
                build(compiler, path, dest, target)
                data = dest.read_bytes()
                assert images.setdefault((label, target), data) == data, dest
                if host == target:
                    actual = run([*runner, dest])
                    if actual != output:
                        lines = itertools.zip_longest(actual.splitlines(True), output.splitlines(True))
                        line, pair = next((i, pair) for i, pair in enumerate(lines, 1) if pair[0] != pair[1])
                        raise AssertionError((dest, line, pair))
        cell_checks(compiler, tmp, host, runner)
        integration(compiler, tmp, host, targets, runner)
        count = diagnostics(compiler, tmp, rejected)
        print(f"{host} passed {sum(len(out.splitlines()) for _, _, out in cases)} output lines, "
              f"{len(rejected)} arithmetic errors, {count} rejected builds per target, 2 call diagnostics, "
              "strict borrows and must-use with signed guards and wildcards")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.py [STAGED_COMPILER_DIRECTORY]")
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory), Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else None)
