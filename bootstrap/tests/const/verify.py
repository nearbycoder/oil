"""Exercise unsigned constant evaluation with locally built Linux compilers."""
import itertools
import json
import operator
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, hosts

MAX = 2**64 - 1
MAIN = "fn main()->unit{}"
CHAIN = "const C0:u64=1;\n" + "".join(
    f"const C{i}:u64=C{i-1}+1;\n" for i in range(1, 2048)
)


def arithmetic():
    # Exercise every pair of operators with and without explicit grouping.
    ops = [
        ("|", 1, operator.or_), ("^", 2, operator.xor), ("&", 3, operator.and_),
        ("+", 4, operator.add), ("-", 4, operator.sub), ("*", 5, operator.mul),
        ("/", 5, operator.floordiv), ("%", 5, operator.mod),
    ]
    rows = ["const X:u64=1007; const Y:u64=14; const Z:u64=3;"]
    output = []
    for (a, p, left), (b, q, right) in itertools.product(ops, repeat=2):
        first = right(left(1007, 14), 3)
        second = left(1007, right(14, 3))
        for expr, value in [(f"X{a}Y{b}Z", first if p >= q else second),
                            (f"(X{a}14){b}Z", first), (f"X{a}(Y{b}3)", second)]:
            assert 0 <= value <= MAX
            rows.append(f"const R{len(output)}:u64={expr};")
            output.append(f"{value}\n")
    rows.append("fn main()->unit needs{stdout}{")
    rows.extend(f"print(R{i});" for i in range(len(output)))
    return "\n".join([*rows, "}"]), "".join(output).encode()


def programs(folder):
    def source(name, text):
        path = folder / f"{name}.oil"
        path.write_text(text)
        return path

    yield HERE / "protocol/main.oil", b"253\n0\n65527\n"
    expressions, expected = arithmetic()
    yield source("arithmetic", expressions), expected
    # Fill the name table, operator stack and live slots in the same build.
    crowded = (CHAIN + "fn main()->unit needs{stdout}{" +
               "".join(f"let v{i}=C{i};" for i in range(64)) +
               "print(C2047);print(v63);print(deep())}" +
               "fn deep()->u64[0..=" + "(" * 512 + "C2047" + ")" * 512 + "]{C0}")
    yield source("capacity", crowded), b"2048\n64\n1\n"
    yield source("wide", f"""
        const ZERO:u64=1-1;
        const MAX:u64=6148914691236517205 * 3;
        const HIGH:u64=MAX / 2 + 1;
        const LOW:u64=(MAX ^ HIGH) | (MAX * ZERO);
        const DIVISOR:u64=MAX % HIGH;
        fn main()->unit needs{{stdout}}{{
            print(MAX); print(HIGH); print(LOW); print(MAX / DIVISOR);
            print(MAX % DIVISOR); print(MAX * ZERO); print(ZERO * MAX)
        }}
    """), f"{MAX}\n{2**63}\n{2**63-1}\n2\n1\n0\n0\n".encode()
    yield source("labels", """
        const Count:u64=2+1;
        record R(Count:u64[0..=Count-1]);
        enum E{Count(R)}
        fn main()->unit needs{stdout}{
            for i in range(Count){
                match E.Count(R(Count:i)){E.Count(row){print(row.Count)}}
            }
        }
    """), b"0\n1\n2\n"


def invalid():
    # @ marks the exact byte required of both the checker and the builder.
    for expr, error in [
        (f"@{MAX+1}", "integer overflow"), (f"({MAX}@+1)*0", "possible addition overflow"),
        ("2@-3+1", "possible underflow"), ("4294967296@*4294967296", "possible multiplication overflow"),
        ("1@/(N-N)", "possible division by zero"), ("N@%0", "possible division by zero"),
    ]:
        yield f"const N:u64=2; const A:u64={expr};", error, "range"
    for expr in ["cell(0)", "print(0)", "wrap_add(1,2)", "sat_add(1,2)", "f()"]:
        yield f"const A:u64=@{expr}; fn f()->u64{{2}}", "call in constant expression", "check"
    for expr in ['"a"', "false", "-1", ""]:
        yield f"const A:u64=@{expr};", "expected constant expression", "check"
    yield "const A:@bool=true;", "expected u64 constant", "check"
    yield "const A:u64=42 @", "missing constant terminator", "check"
    yield "fn f()->u64{1} @const A:u64=1;", "constants must precede functions", "check"
    yield "fn f()->u64{g()} @const A:u64=1; fn g()->u64{1}", "constants must precede functions", "check"
    yield "const A:u64=1@==1;", "expected unsigned constant operator", "check"
    yield "const A:u64=@A;", "unknown constant", "name"
    yield "const A:u64=@B; const B:u64=1;", "unknown constant", "name"
    yield "const @true:u64=1;", "invalid constant name", "name"
    for prefix in [
        "const @cell:u64=1;", "const @print:u64=1;", "const @A:u64=2;",
        "record @A(x:u64);", "enum @A{X(u64)}", "fn @A()->u64{1}",
        "fn caller()->u64{later()} fn @A()->u64{0} fn later()->u64{0}",
    ]:
        yield "const A:u64=1; " + prefix, "duplicate constant", "name"
    yield "record A(x:u64); const @A:u64=1;", "duplicate constant", "name"
    for body in ["fn f(@A:u64)->u64{A}", "fn f()->unit{let @A=1;}", "fn f()->unit{for @A in range(2){}}"]:
        yield "const A:u64=2; " + body, "shadowed binding", "name"
    yield "const A:u64=1; fn f<@A>(x:A)->A{x}", "invalid type parameter", "check"
    yield "const A:u64=1; fn f()->u64{@A()}", "constant is not callable", "check"
    yield "const A:u64=1; const @B:u64[A..=A+2]=0;", "constant outside declared range", "range"
    yield "const A:u64=1; const @B:u64[A..=A+2]=4;", "constant outside declared range", "range"
    yield "const A:u64=1; const B:u64[A..=A+2]=2; fn f()->u64{B@-3}", "possible underflow", "range"
    yield "const A:u64=2; record P(x:u64[A..=@A-1]);", "empty integer range", "range"
    yield "const A:u64=0; fn f()->u64[0..=1@/A]{0}", "possible division by zero", "range"
    yield "const A:u64=2; fn f()->u64{1@/(A-2)}", "possible division by zero", "range"
    yield "const A:u64=2; fn f()->unit{let @x:u64[A..=A+1]=1;}", "binding outside declared range", "range"
    yield "const A:u64=2; fn @f()->u64[A..=A]{0}", "return outside declared range", "range"
    yield "const A:u64=2; fn f()->u64{A@-3}", "possible underflow", "range"
    yield "const A:u64=2; record R(n:u64[0..=A-1]); fn f()->R{R(@A)}", "field outside declared range", "range"
    yield "const A:u64=2; fn f(n:u64[A..=A])->u64{n} fn g()->u64{f(@1)}", "argument outside declared range", "range"
    yield "fn f(x:u64)->u64[0..=@x]{0}", "expected integer bound", "check"
    yield "const A:u64=" + "(" * 512 + "@(1)" + ")" * 512 + ";", "constant expression nesting limit", "check"
    yield CHAIN + "const @Extra:u64=1;", "too many constants", "check"


def run(args, status=0, **kwargs):
    p = subprocess.run(args, capture_output=True, timeout=20, **kwargs)
    assert p.returncode == status, p
    return p


def reject(compiler, targets, folder, marked, message, code, caller=None):
    path = folder / "invalid.oil"
    before, after = marked.encode().split(b"@")
    path.write_bytes(before + after)
    root = path
    if caller:
        root = folder / "caller.oil"
        root.write_text(caller)
    base = root.stat().st_size + 1 if caller else 0
    expected = dict(code=code, message=message, byte=len(before), combinedByte=base + len(before),
                    line=before.count(b"\n") + 1, column=len(before.rsplit(b"\n", 1)[-1]) + 1, file=str(path))
    p = run([*compiler, "check", "--json", root], 2)
    assert not p.stderr and json.loads(p.stdout)["diagnostics"] == [expected], (p, expected)
    for target in targets:
        dest = folder / "invalid"
        p = run([*compiler, "build", root, "-o", dest, "--target", target], 2)
        assert not dest.exists() and not p.stdout and p.stderr == f"{message} {base + len(before)}\n".encode(), p


def erasure(compiler, target, folder):
    # Both operand orders narrow guards. Constants also reach immediate,
    # division and literal-index instruction selection after a forward call.
    body = """
        fn main()->unit needs{native,stdout}{
            let old=put_cell(INDEX,LIMIT);
            print(test(cell(INDEX))); print(test(0)); print(test(25)); print(next(5))
        }
        fn test(x:u64)->u64{
            if LIMIT>x { LIMIT-x } else {
                if x>LIMIT { x/LIMIT } else { x%LIMIT }
            }
        }
        fn next(x:u64)->u64{if x<LIMIT { x+1 } else { 0 }}
    """
    named = "const INDEX:u64=1+2; const LIMIT:u64=INDEX*4;" + body
    plain = body.replace("INDEX", "3").replace("LIMIT", "12")
    images = []
    for name, program in [("named", named), ("plain", plain)]:
        path = folder / f"{name}.oil"
        path.write_text(program)
        dest = folder / f"{name}-{target}"
        build(compiler, path, dest, target)
        images.append(dest.read_bytes())
    assert images[0] == images[1], target


def inputs(compiler, runner, folder):
    # A dependency can also appear explicitly in either order.
    root = HERE / "protocol/main.oil"
    units = root.with_name("units.oil")
    reports = [run([*compiler, "check", "--json", *paths]).stdout
               for paths in [(root,), (root, units), (units, root)]]
    assert reports[0] == reports[1] == reports[2], reports
    # These two names share a bucket. A later explicit file contributes
    # constants for earlier functions, just like a file of record types.
    entry = "fn main()->unit needs{stdout}{print(K)}"
    constants = "const widget0018:u64=18; const widget0102:u64=102; const K:u64=widget0102-widget0018;"
    app = folder / "app.oil"
    values = folder / "values.oil"
    app.write_text(entry)
    values.write_text(constants)
    dest = folder / "explicit"
    run([*compiler, "build", app, values, "-o", dest])
    assert run([*runner, dest]).stdout == b"84\n"
    assert run(compiler, input=(constants + entry).encode()).stdout == dest.read_bytes()
    # The boundary between explicit input fragments can split an initializer.
    values.write_text("const K:u64=100-")
    app.write_text("16;" + entry)
    run([*compiler, "build", values, app, "-o", folder / "split"])
    assert (folder / "split").read_bytes() == dest.read_bytes()
    # The generated model driver has its own private parameter named i.
    values.write_text("const i:u64=0;")
    models = [BOOT / "models/fixed.oil", BOOT / "models/counter.oil"]
    run([*compiler, "model", values, *models, "-o", folder / "with-constant"])
    run([*compiler, "model", *models, "-o", folder / "without-constant"])
    assert (folder / "with-constant").read_bytes() == (folder / "without-constant").read_bytes()


def verify(tmp, seeds):
    runners, targets = hosts()
    if "linux-x64" not in targets:
        raise SystemExit("Need Linux x64 or ARM64")
    if seeds is None:
        seeds = tmp
        host = next(iter(runners))
        for target in targets:
            build([BOOT / "seeds" / f"oil-{host}"], BOOT / "oil.oil", tmp / f"oil-{target}", target)
    images = {}
    for host, runner in runners.items():
        folder = tmp / host
        folder.mkdir()
        compiler = [*runner, seeds / f"oil-{host}"]
        inputs(compiler, runner, folder)
        for src, expected in programs(folder):
            report = json.loads(run([*compiler, "check", "--json", src]).stdout)
            assert report["ok"] and not report["diagnostics"], report
            for target in targets:
                dest = folder / f"{src.stem}-{target}"
                build(compiler, src, dest, target)
                data = dest.read_bytes()
                assert images.setdefault((src.stem, target), data) == data, dest
                if target == host:
                    assert len(data) == report["imageBytes"]
                    p = run([*runner, dest])
                    assert p.stdout == expected and not p.stderr, p
        for target in targets:
            erasure(compiler, target, folder)
        for count, (marked, message, code) in enumerate(invalid(), 1):
            reject(compiler, targets, folder, marked + MAIN, message, code)
        reject(compiler, targets, folder, "// λ\nconst N:u64=2;\nconst Z:u64=N@-3;",
               "possible underflow", "range", "use invalid;" + MAIN)
        reject(compiler, targets, folder, "@const N:u64=1+", "missing constant terminator", "check",
               "use invalid; 2;" + MAIN)
        reject(compiler, targets, folder, "use values; const @i:u64=3;" + MAIN, "duplicate constant", "name")
        print(f"{host} verified constant evaluation, literal-equivalent code and {count + 3} rejections "
              f"for {', '.join(targets)}")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [STAGED_COMPILERS_DIRECTORY]")
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp), Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else None)
