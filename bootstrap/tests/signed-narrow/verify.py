"""Compare full-word signed annotations with explicit i64 intervals on each target."""
import itertools
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, check, hosts

WIDTHS = (8, 16, 32)


def limits(width):
    half = 1 << (width - 1)
    return -half, half - 1


def explicit(program):
    # A written subrange replaces the width's default interval.
    def replace(match):
        lo, hi = limits(int(match[1]))
        return "i64" + match[2] if match[2] else f"i64[{lo}..={hi}]"

    return re.sub(r"\bi(8|16|32)\b(\s*\[)?", replace, program)


def arithmetic():
    functions, calls, expected = [], [], []
    for width in WIDTHS:
        lo, hi = limits(width)
        ty, wide = f"i{width}", f"i{2 * width}"
        functions.append(f"""
            fn clip{width}(x:i64)->{ty}{{
                if {lo}>x {{{lo}}} else {{if x>{hi} {{{hi}}} else {{x}}}}
            }}
            fn step{width}(x:{ty})->{ty}{{if x!={hi} {{x+1}} else {{x}}}}
            fn test{width}(x:{ty}[{lo}..={hi}],y:{ty})->unit needs{{stdout}}{{
                let restored:{ty}=(x-1)+1;
                let diff:{wide}=x-y;
                let product:{wide}=x*y;
                let quotient:{wide}=x/-1;
                print(restored); print(step{width}(x));
                print(diff); print(product); print(quotient)
            }}
        """)
        edges = [lo, lo + 1, -1, 0, 1, hi - 1, hi]
        inputs = [-(1 << 63), lo - 1, *edges, hi + 1, (1 << 63) - 1]
        if width == 8:
            inputs = range(lo - 1, hi + 2)
        for n, y in itertools.product(inputs, edges):
            x = min(hi, max(lo, n))
            calls.append(f"test{width}(clip{width}({n}),{y});")
            expected.extend([x, min(hi, x + 1), x - y, x * y, -x])
    return "\n".join(["fn main()->unit needs{stdout}{", *calls, "}", *functions]), expected


def capacity():
    # Every signed parameter is indexed and every narrow one also has a range.
    params = ",".join(f"p{i}:i{WIDTHS[i % 3]}" for i in range(16))
    return "\n".join(f"fn row{j}({params})->i64{{p15}}" for j in range(512))


def programs():
    yield "samples", (HERE / "samples.oil").read_text(), [-32768, 32767, -1, -2147483647, 2147483647, 7]
    yield "arithmetic", *arithmetic()
    args = ",".join(["0"] * 15 + ["-128"])
    yield "capacity", capacity() + f"fn main()->unit needs{{stdout}}{{print(row511({args}))}}", [-128]
    yield "proofs", """
        record Reading(x:i16, bias:i8[-8..=-1]);
        enum Input { Data(Reading), Missing(bool) }
        fn read(input:Input)->i8 {
            match input {
                Input.Data(r) if r.x >= -128 { if r.x <= 127 { r.x } else { 127 } }
                Input.Data(r) { r.bias }
                _ { 0 }
            }
        }
        fn copy(r:Reading)->result<Reading,u64>{ok(r)}
        fn main()->unit needs{stdout}{
            match copy(Reading(-128,-8)) {
                ok(r) {
                    print(read(Input.Data(r)));
                    print(read(Input.Data(Reading(x:-129,..r))));
                    print(read(Input.Data(Reading(x:128,..r))));
                    while r.x < 0 { let n:i16[-32768..=-1]=r.x; print(n/r.bias); break }
                }
                err(e){ print(e) }
            };
            print(read(Input.Missing(true)));
            let v:i32 = -0;
            let zero:i8[0..=0]=v;
            print(zero)
        }
    """, [-128, -8, 127, 16, 0, 0]


def failures():
    # @ denotes the expected byte after removing the marker.
    for width in WIDTHS:
        ty = f"i{width}"
        lo, hi = limits(width)
        field = f"record R(x:{ty});"
        for n in (lo - 1, hi + 1):
            yield f"fn f()->unit{{let @x:{ty}={n};}}", "binding outside declared range"
            yield f"fn @f()->{ty}{{{n}}}", "return outside declared range"
            yield (f"fn f()->unit{{g(-1,true,1,@{n})}}fn g(a:i8,b:bool,c:u8,x:{ty})->unit{{}}",
                   "argument outside declared range")
            yield field + f"fn f()->R{{R(@{n})}}", "field outside declared range"
            yield field + f"fn f(r:R)->R{{R(x:@{n},..r)}}", "field outside declared range"
            yield f"fn f(x:{ty}[@{n}..=0])->unit{{}}", "integer bound exceeds type"
            yield f"record R(x:{ty}[0..=@{n}]);", "integer bound exceeds type"
        yield f"fn f()->{ty}[-1..=@-2]{{-1}}", "empty integer range"
        yield f"fn f()->unit{{let @x:{ty}[-3..=-1]=0;}}", "binding outside declared range"
        yield f"fn f()->unit{{let x:{ty}[@{lo-1}..=-1]=-1;}}", "integer bound exceeds type"
        yield f"fn f()->{ty}[1..=@{hi+1}]{{1}}", "integer bound exceeds type"
        yield f"fn @f(x:{ty})->{ty}[-5..=5]{{x}}", "return outside declared range"
        yield f"fn @f(x:i64)->{ty}{{if x<{lo}{{0}}else{{x}}}}", "return outside declared range"
        yield f"fn @f(x:i64)->{ty}{{if x>{hi}{{0}}else{{x}}}}", "return outside declared range"
        for expr in ["x+1", "x-1", "-x", "x/-1", "if x<0{x}else{x+1}"]:
            yield f"fn @f(x:{ty})->{ty}{{{expr}}}", "return outside declared range"
        yield f"fn f(x:{ty})->i64{{1@/x}}", "possible division by zero"
        yield f"fn f(x:{ty})->u64{{@wrap_add(x,1)}}", "invalid arguments"
        yield f"fn f(x:{ty},y:u{width})->bool{{x<y@}}", "operator type mismatch"
        yield f"fn f(x:u{width})->unit{{let y:{ty}=x@;}}", "binding type mismatch"
        yield f"fn @f(x:{ty})->u{width}{{x}}", "return type mismatch"
        yield field + f"fn f(x:u{width})->R{{R(@x)}}", "record field type mismatch"
        yield f"fn f()->result<@{ty},u64>{{ok(0)}}", "invalid result payload type"
        yield f"fn f()->result<u64,@{ty}>{{err(0)}}", "invalid result payload type"
        yield f"fn f()->option<@{ty}>{{none}}", "invalid option payload type"
        yield f"enum T{{V(@{ty})}}", "invalid variant payload type"
        for wider in (*WIDTHS, 64):
            if wider > width:
                yield f"fn @f(x:i{wider})->{ty}{{x}}", "return outside declared range"
                yield (f"fn f()->unit{{take(@give())}}fn give()->i{wider}{{1}}fn take(x:{ty})->unit{{}}",
                       "argument outside declared range")
    yield "fn f(x:i32)->i64{x*x@*2}", "possible i64 overflow"
    yield "fn f(x:i8)->i8{x@&127}", "unsupported i64 operator"
    yield "fn @f()->i8{fold i in range(1) with a=-1{a}}", "return outside declared range"
    yield "fn f()->unit{let x:i8=wrap_add(1,1)@;}", "binding type mismatch"
    yield "fn f(x:i8)->unit{take(@x)}fn take(x:i8[-10..=-1])->unit{}", "argument outside declared range"
    yield "fn f(x:i16)->unit{if x>=-128{if x<=127{let n:i8=x;}};let @y:i8=x;}", "binding outside declared range"
    yield "record R(x:i8);fn f(r:R)->R{if r.x>0{let y=r.x;};R(@r.x-1)}", "field outside declared range"
    yield "fn f()->unit{let u=1;take(@u)}fn take(x:i8)->unit{}", "expected i64 argument"
    yield "fn f(x:i8)->unit{@take(x)}fn take(x:u8)->unit{}", "invalid arguments"
    yield "fn id<T>(x:T)->T{x}fn f(x:i8)->i8{id(@x)}", "invalid type argument"
    yield "record Box<T>(value:T);fn f(x:Box<@i8>)->unit{}", "invalid type argument"
    yield "fn f(g:fn(@i8)->bool)->unit{}", "expected unrestricted callback scalar"
    yield "export fn f(x:i16@)->u64{0}", "export requires scalar parameters"
    yield "export fn f()->i32@{0}", "export requires scalar return"
    yield "const C:@i8=1;", "expected u64 constant"
    yield "const C:u64=1;fn f(x:i8[0..=@C])->unit{}", "expected i64 decimal literal"
    yield "fn f(x:@i08)->unit{}", "unknown type"
    yield "fn f(x:@i32x)->unit{}", "unknown type"
    yield capacity() + "fn extra()->i8@{0}", "too many signature ranges"
    yield capacity() + "fn extra(x:i64@)->unit{}", "too many indexed parameters (limit 8192)"


def diagnostic(compiler, path, *flags):
    p = subprocess.run([*compiler, "check", "--json", *flags, path], capture_output=True, timeout=15)
    assert p.returncode == 2 and not p.stderr, (path.read_text()[-150:], p)
    issue, = json.loads(p.stdout)["diagnostics"]
    return issue


def diagnostics(compiler, tmp, targets):
    path = tmp / "invalid.oil"
    for count, (marked, message) in enumerate(failures(), 1):
        path.write_text(marked.replace("@", "") + " fn main()->unit{}")
        issue = diagnostic(compiler, path)
        ranged = message.endswith("range") or message == "integer bound exceeds type" or message.startswith("possible")
        assert issue["code"] == ("range" if ranged else "check"), issue
        assert (issue["message"], issue["byte"]) == (message, marked.index("@")), (marked[-150:], issue)
        for target in targets:
            build(compiler, path, tmp / "invalid", target, message)
    for width in WIDTHS:
        for arg in ("", "true"):
            path.write_text(f"fn main()->unit{{f(-1,0,{arg})}}fn f(a:i8,b:u8,x:i{width}[-1..=1])->unit{{}}")
            issue = diagnostic(compiler, path, "--detail")
            assert issue["code"] == ("call.type" if arg else "call.missing"), issue
            assert issue["expectedType"] == f"i{width}" and issue["parameter"] == "x", issue
    return count


def verify(tmp, stages):
    runners, targets = hosts()
    if stages is None:
        stages = tmp
        host = next(iter(runners))
        for target in targets:
            build([BOOT / "seeds" / f"oil-{host}"], BOOT / "oil.oil", stages / f"oil-{target}", target)
    images = {}
    for host, runner in runners.items():
        compiler = [*runner, stages / f"oil-{host}"]
        total = 0
        for label, program, values in programs():
            path = tmp / f"{label}.oil"
            total += len(values)
            for version, text in enumerate((program, explicit(program))):
                path.write_text(text)
                check(compiler, path)
                for target in targets:
                    dest = tmp / f"{label}-{host}-{target}-{version}"
                    build(compiler, path, dest, target)
                    data = dest.read_bytes()
                    assert images.setdefault((label, target), data) == data, dest
                    if target == host and version == 0:
                        p = subprocess.run([*runner, dest], capture_output=True, timeout=15)
                        assert p.returncode == 0 and not p.stderr, p
                        assert p.stdout == "".join(f"{n}\n" for n in values).encode(), dest
        count = diagnostics(compiler, tmp, targets)
        print(f"{host} passed {total} values, {count} rejected builds per target, "
              f"6 call diagnostics and identical i64 images for {', '.join(targets)}")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [STAGED_COMPILERS_DIRECTORY]")
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder), Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else None)
