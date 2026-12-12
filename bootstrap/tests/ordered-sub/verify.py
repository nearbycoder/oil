"""Check direct unsigned local subtraction and the scope of each order proof."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, check, hosts


def failures():
    # Mark the exact operation that should fail, even after a valid subtraction.
    underflow = "possible underflow"
    for op in ("<", "<=", ">", ">="):
        smaller, larger = ("a", "b") if op[0] == "<" else ("b", "a")
        yield f"if a {op} b {{ {smaller}@-{larger} }} else {{ 0 }}", underflow
        yield f"if a {op} b {{ 0 }} else {{ {larger}@-{smaller} }}", underflow
    for body in (
        "if b>a { let n=b-a; }; b@-a",
        "if b>a { let n=b-a; }; if true { b@-a } else { 0 }",
        "if b>a { if b>c { let n=b-c; }; b@-c } else { 0 }",
        "if true { let x=b; if x>a { let n=x-a; } }; if true { let x=c; x@-a } else { 0 }",
        "if b>a { c@-a } else { 0 }",
        "if b>a { b@-c } else { 0 }",
        "if b>a { let copy=b; copy@-a } else { 0 }",
        "if b!=a { b@-a } else { 0 }",
        "if b>a || true { b@-a } else { 0 }",
        "if b>a && c>0 { b@-a } else { 0 }",
        "if wrap_add(b,1)>a { b@-a } else { 0 }",
        "if b>a*0 { b@-a } else { 0 }",
        "if b>a { 0*b@-a } else { 0 }",
        "if a<100 { if b>a { b@-a*2 } else { 0 } } else { 0 }",
        "if b>a { wrap_add(b,1)@-a } else { 0 }",
        "if b>a { b-a@-a } else { 0 }",
        "if b>=a { let d=b-a; d@-1 } else { 0 }",
        "if b<4 { if a>7 { if b>a { b@-a } else { 0 } } else { 0 } } else { 0 }",
        "while b>a { let n=b@-a; break }; 0",
        "if b>a { fold i in range(2) with n=b { n@-a } } else { 0 }",
        "fold i in range(2) with n=b { if n>a { n@-a } else { 0 } }",
        "fold i in range(2) with n=b { if n<a { a@-n } else { 0 } }",
        "fold i in range(2) with n=b { if a>i { a@-i } else { 0 } }",
    ):
        yield body, underflow
    yield "if b>a { let @b=c; b-a } else { 0 }", "shadowed binding"
    yield "if b>=a { 1@/(b-a) } else { 0 }", "possible division by zero"
    yield "if b>a { let n=b-a; 1@/a } else { 0 }", "possible division by zero"
    yield "if b>a { b-a@+1 } else { 0 }", "possible addition overflow"
    yield "if b>a { let @n:u8=b-a; n } else { 0 }", "binding outside declared range"


def verify(tmp, compilers):
    runners, targets = hosts()
    source = HERE / "ordered.oil"
    expected = source.with_suffix(".out").read_bytes()
    images = {}
    for host, runner in runners.items():
        compiler = [*runner, compilers / f"oil-{host}"]
        check(compiler, source)
        for target in targets:
            exe = tmp / f"{host}-{target}"
            build(compiler, source, exe, target)
            data = exe.read_bytes()
            assert images.setdefault(target, data) == data, (host, target)
            if host == target:
                p = subprocess.run([*runner, exe], capture_output=True, timeout=15)
                assert p.returncode == 0 and p.stdout == expected and not p.stderr, p
        bad = tmp / "bad.oil"
        for count, (body, message) in enumerate(failures(), 1):
            text = "fn bad(a:u64,b:u64,c:u64)->u64 { " + body + " } fn main()->unit {}"
            bad.write_text(text.replace("@", ""))
            p = subprocess.run([*compiler, "check", "--json", bad], capture_output=True, timeout=15)
            assert p.returncode == 2 and not p.stderr, (body, p)
            issue, = json.loads(p.stdout)["diagnostics"]
            assert issue["byte"] == text.index("@") and issue["message"] == message, (body, issue)
            for target in targets:
                build(compiler, bad, tmp / "invalid", target, message)
        print(f"{host} verified ordered differences and {count} rejections for {', '.join(targets)}")
    if len(runners) > 1:
        print("Both Linux compilers produced identical images per target")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [COMPILER_DIRECTORY]")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        if len(sys.argv) == 2:
            compilers = Path(sys.argv[1])
        else:
            compilers = tmp
            runners, targets = hosts()
            for target in targets:
                for i, (host, runner) in enumerate(runners.items()):
                    dest = tmp / (f"seed-{host}-{target}" if i else f"oil-{target}")
                    build([*runner, BOOT / "seeds" / f"oil-{host}"], BOOT / "oil.oil", dest, target)
                    assert dest.read_bytes() == (tmp / f"oil-{target}").read_bytes(), (host, target)
        verify(tmp, compilers)
