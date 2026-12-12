"""Check strict unsigned differences, branch scope and both Linux rebuilds."""
import argparse
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, check, hosts
from ranges.verify import MAX

VALUES = (0, 1, 2**63 - 1, 2**63, MAX - 1, MAX)


def guards():
    # x > y holds in exactly the marked arm, including on the false
    # edge of a weak comparison. The other arm must allow equality.
    for x, y in (("a", "b"), ("b", "a")):
        yield x, y, f"{x}>{y}", True
        yield x, y, f"{y}<{x}", True
        yield x, y, f"{x}<={y}", False
        yield x, y, f"{y}>={x}", False


def branch(test, first, strict, weak):
    yes, no = (strict, weak) if first else (weak, strict)
    return f"if {test} {{ {yes} }} else {{ {no} }}"


def matrix(path):
    functions, calls, expected = [], [], []
    for i, (x, y, test, first) in enumerate(guards()):
        strict = (f"let gap:u64[1..={MAX}]={x}-{y}; "
                  f"print({MAX}/({x}-{y})); print({MAX}%gap); gap-1")
        body = branch(test, first, strict, f"{y}-{x}")
        functions.append(f"fn g{i}(a:u64,b:u64)->u64 needs{{stdout}}{{{body}}}")
        for a, b in itertools.product(VALUES, repeat=2):
            calls.append(f"print(g{i}({a},{b}));")
            d = a - b if x == "a" else b - a
            if d > 0:
                expected.extend([MAX // d, MAX % d, d - 1])
            else:
                expected.append(-d)
    path.write_text("\n".join([*functions, "fn main()->unit needs{stdout}{", *calls, "}"]))
    return "".join(f"{n}\n" for n in expected).encode()


def failures():
    zero = "possible division by zero"
    underflow = "possible underflow"
    params = "a:u64,b:u64"
    for x, y, test, first in guards():
        wrong = f"{y}@-{x}"
        yield params, branch(test, first, wrong, "0"), underflow
        yield params, branch(test, first, "0", f"{x}@-{y}"), underflow
        yield params, branch(test, first, f"{x}-{y}@-2", "0"), underflow
        yield params, branch(test, first, "0", f"{y}-{x}@-1"), underflow
        yield params, branch(test, first, "0", f"1@/({y}-{x})"), zero
        yield params, branch(test, first, "0", f"1@%({y}-{x})"), zero

    for body in (
        "if b>a { let n=b-a; }; b@-a",
        "if b>a { b-a@-a } else { 0 }",
        "if b>a { 0*b@-a } else { 0 }",
        "if b>a { let x=b; x@-a } else { 0 }",
        "if b>a { fold i in range(3) with n=b { n@-a } } else { 0 }",
        "fold i in range(3) with n=b { if n>a { n@-a } else { 0 } }",
        "if b>a { let n=b-a; }; if true { b@-a } else { 0 }",
    ):
        yield params, body, underflow
    for body in (
        "if b>a { 1@/(b-a-1) } else { 0 }",
        "if a>a { 1@/(a-a) } else { 0 }",
        "if b>a { if a>=b { 1@/(b-a) } else { 0 } } else { 0 }",
        "if b>=a { if b>a { 1/(b-a) } else { 1@/(b-a) } } else { 0 }",
        "let d=if b>a { b-a } else { 0 }; 1@/d",
    ):
        yield params, body, zero
    yield params, "if b>a { b-a@+1 } else { 0 }", "possible addition overflow"

    # Touching intervals already prove subtraction safe. Any mistaken
    # transfer of strictness here would also allow the division.
    touching = "a:u8[0..=8],b:u8[8..=20]"
    for body in (
        "1@/(b-a)",
        "if a==b { 1@/(b-a) } else { 0 }",
        "if b!=a { 0 } else { 1@/(b-a) }",
        "if b>a { 1@/(0+b-a) } else { 0 }",
        "if b>a { 1@/(b-a*1) } else { 0 }",
        "if wrap_add(b,1)>a { 1@/(b-a) } else { 0 }",
        "if b>a*0 { 1@/(b-a) } else { 0 }",
        "if b>a || true { 1@/(b-a) } else { 0 }",
        "if b>a { let x=a; 1@/(b-x) } else { 0 }",
        "let x=b; if x>a { 1@/(b-a) } else { 0 }",
        "if b>a { let d=b-a; }; if b>=a { 1@/(b-a) } else { 0 }",
        "if true { let x=b; if x>a { let d=x-a; } }; if true { let x=b; 1@/(x-a) } else { 0 }",
        "while b>a { let d=1@/(b-a); break }; 0",
    ):
        yield touching, body, zero
    yield "a:u8[1..=2],b:u8[0..=1]", "if b>a { 1@/(b-a) } else { 0 }", zero
    yield "a:u8[4..=6],b:u8[0..=3]", "if b>a { b@-a } else { 0 }", underflow
    yield "a:u8[0..=0]", "fold i in range(2) with n=1 { if n>a { 1@/(n-a) } else { 0 } }", zero
    yield "a:u8[1..=2]", "fold i in range(2) with n=1 { if a>i { 1@/(a-i) } else { 0 } }", zero
    for bounds in ("2..=40", "1..=39"):
        yield ("a:u8[10..=30],b:u8[20..=50]", f"if b>a {{ let @d:u8[{bounds}]=b-a; d }} else {{ 1 }}",
               "binding outside declared range")


def rebuild(tmp, runners, targets):
    # Compare each target across seed hosts and one further self-build.
    for stage, source in enumerate((BOOT / "seeds", tmp)):
        for host, runner in runners.items():
            for target in targets:
                canonical = tmp / f"oil-{target}"
                dest = tmp / f"{stage}-{host}-{target}" if canonical.exists() else canonical
                build([*runner, source / f"oil-{host}"], BOOT / "oil.oil", dest, target)
                assert dest.read_bytes() == canonical.read_bytes(), (stage, host, target)
    return tmp


def verify(tmp, args):
    runners, targets = hosts()
    if args.both and len(runners) != 2:
        raise SystemExit("Set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 for --both")
    compilers = args.directory or rebuild(tmp, runners, targets)
    generated = tmp / "matrix.oil"
    programs = {generated: matrix(generated), HERE / "strict.oil": (HERE / "strict.out").read_bytes()}
    images = {}
    for host, runner in runners.items():
        compiler = [*runner, compilers / f"oil-{host}"]
        for source, expected in programs.items():
            check(compiler, source)
            for target in targets:
                exe = tmp / f"{source.stem}-{host}-{target}"
                build(compiler, source, exe, target)
                data = exe.read_bytes()
                assert images.setdefault((source, target), data) == data, (source, host, target)
                # Enabling obligation checks also uses the active if frames.
                checked = exe.with_suffix(".checked")
                subprocess.run([*compiler, "build", "--must-use", "--strict-borrows", source,
                                "-o", checked, "--target", target], check=True, timeout=15)
                assert checked.read_bytes() == data, (source, host, target)
                if target in runners:
                    p = subprocess.run([*runners[target], exe], capture_output=True, timeout=15)
                    assert p.returncode == 0 and not p.stderr and p.stdout == expected, (source, p)
        bad = tmp / "bad.oil"
        for count, (params, body, message) in enumerate(failures(), 1):
            marked = f"fn bad({params})->u64 {{ {body} }} fn main()->unit {{}}"
            bad.write_text(marked.replace("@", ""))
            p = subprocess.run([*compiler, "check", "--json", bad], capture_output=True, timeout=15)
            assert p.returncode == 2 and not p.stderr, (marked, p)
            issue, = json.loads(p.stdout)["diagnostics"]
            assert (issue["code"], issue["message"], issue["byte"]) == (
                "range", message, marked.index("@")), (marked, issue)
            for target in targets:
                build(compiler, bad, tmp / "invalid", target, message)
        print(f"{host} verified {sum(len(p.splitlines()) for p in programs.values())} output values "
              f"and {count} rejections for {', '.join(targets)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", help="use existing compilers instead of rebuilding")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder), parser.parse_args())
