"""Check the native inclusive-range rules, including their workspace boundary."""
import json
import operator
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = HERE.parents[1] / "seeds"
MAX = (1 << 64) - 1
TARGETS = ("linux-x64", "linux-arm64")
OPS = {"<": operator.lt, ">": operator.gt, "<=": operator.le, ">=": operator.ge,
       "==": operator.eq, "!=": operator.ne}


def guards():
    # Exhaust all values of small parameter intervals at both machine limits.
    # A disconnected set (x != 2, for instance) is represented by its hull.
    functions = []
    calls = []
    expected = []
    for lo in (0, 7, MAX - 3):
        hi = lo + 3
        for n in range(max(0, lo - 1), min(MAX, hi + 1) + 1):
            for symbol, op in OPS.items():
                for reverse in (False, True):
                    test = f"{n}{symbol}x" if reverse else f"x{symbol}{n}"
                    groups = {True: [], False: []}
                    for value in range(lo, hi + 1):
                        groups[op(n, value) if reverse else op(value, n)].append(value)
                    arms = []
                    for outcome, values in groups.items():
                        check = ""
                        if values:
                            check = f"let v:u64[{min(values)}..={max(values)}]=x;"
                        arms.append(check + str(int(outcome)))
                    name = f"g{len(functions)}"
                    t = f"u64[{lo}..={hi}]"
                    functions.append(f"fn {name}(x:{t})->u64[0..=1]{{if {test} "
                                     f"{{{arms[0]}}}else{{{arms[1]}}}}}")
                    for i in range(lo, hi + 1):
                        calls.append(f"print({name}({i}));")
                        expected.append(f"{int(i in groups[True])}\n")
    program = "\n".join(functions + ["fn main()->unit needs{stdout}{", *calls, "}"])
    return program, "".join(expected).encode()


def crowded(last):
    # 512 * 16 constrained parameters. Look up a pair in the last slot.
    rows = []
    params = ",".join(f"p{j}:u64[{j}..={j}]" for j in range(16))
    for i in range(512):
        rows.append(f"fn row{i}({params})->u64{{p15}}")
    args = ",".join(map(str, range(15)))
    rows.append(f"fn main()->unit needs{{stdout}}{{print(row511({args},{last}))}}")
    return "\n".join(rows)


def failures():
    # @ marks the first byte of the expected diagnostic.
    for source, message in [
        ("fn f(n:u64[9..=@8])->unit{}", "empty integer range"),
        (f"fn f()->u64[0..=@{MAX + 1}]{{1}}", "integer overflow"),
        ("fn f()->u64[@x..=2]{1}", "expected integer bound"),
        ("fn f()->u64[0..=@]{1}", "expected integer bound"),
        ("fn f()->u64[0..@2]{1}", "expected ..="),
        ("fn f()->u64[1. . =@2]{1}", "expected ..="),
        ("fn @f()->u64[1..=4]{0}", "return outside declared range"),
        ("fn @f(b:bool)->u64[1..=4]{if b{1}else{5}}", "return outside declared range"),
        ("fn @f(x:u64)->u64[0..=9]{x}", "return outside declared range"),
        ("fn f()->unit{let @b:u64[0..=4]=5;}", "binding outside declared range"),
        ("fn f()->unit{let @b:u64[1..=4]=0;}", "binding outside declared range"),
        ("fn f()->unit{let @b:u64[0..=1]=if true{let c:u64[0..=9]=5;c}else{1};}",
         "binding outside declared range"),
        ("fn f()->unit{let x:u64[1..=3]=true@;}", "binding type mismatch"),
        ("fn f(x:u64[0..=9])->u64{1@/x}", "possible division by zero"),
        (f"fn f(x:u64[1..={MAX}])->u64{{x@+1}}", "possible addition overflow"),
        ("fn f(x:u64[2..=3])->u64{x@-3}", "possible underflow"),
        ("fn f(x:u64[0..=8])->u64{if x>0{let q=1/x;};1@/x}", "possible division by zero"),
        ("fn f(x:u64)->u64{while x>0{let q=1/x;};1@/x}", "possible division by zero"),
        ("fn f(x:u64)->u64{if x>0 || true{1@/x}else{0}}", "possible division by zero"),
        ("fn f(x:u64)->u64{if x!=1{1@/x}else{1}}", "possible division by zero"),
        ("fn f(x:u64[1..=3])->unit{let n=fold i in range(2) with a=x{1@/a};}",
         "possible division by zero"),
        ("export fn f(x:u64[1..=3])->u64@{x}", "export requires unrestricted parameters"),
        ("fn h(x:u64[1..=3],s:bool)->result{ok(x)} fn f()->unit{let p=defer(h@,1);}",
         "handler requires unrestricted parameters"),
        ("fn h(x:u64,s:u64[0..=1])->result{ok(s)} fn f()->unit{let p=defer(h@,1);}",
         "handler requires unrestricted parameters"),
        ("fn h(x:u64,s:bool)->result{ok(2)} fn k(x:u64[1..=1],s:bool)->result{ok(x)}"
         "fn f()->unit{let p=and_then(defer(h,1),k@);}", "handler requires unrestricted parameters"),
        ("fn h(x:u64,s:bool)->result{err(2)} fn k(x:u64[1..=1],s:bool)->result{ok(x)}"
         "fn f()->unit{let p=recover(defer(h,1),k@);}", "handler requires unrestricted parameters"),
    ]:
        yield source + " fn main()->unit{}", message
    accepts = "fn take(x:u64[2..=4])->u64[2..=4]{x}\n"
    for call in [
        "take(@1)", "take(@5)", "take(@x)", "take(@x%5)",
        "take(@if x==0{2}else{5})", "take(@if x>0{2}else{1})",
        "take(@match ok(0){ok(v){2}err(e){1}})",
        "take(@(take(2)+1))", "take(@wrap_add(1,1))",
        "if x>=2{take(@x)}else{0}", "if x<=4{take(@x)}else{0}",
        "if x>2{if x<=4{take(x)}else{take(@x)}}else{0}",
        "if x>2{if x<=4{let n=take(x);};take(@x)}else{0}",
    ]:
        yield accepts + "fn f(x:u64)->u64{" + call + "} fn main()->unit{}", "argument outside declared range"
    yield ("fn mix(a:u64[1..=1],b:bool,c:u64[4..=5])->u64{a+c}"
           "fn main()->unit{let x=mix(1,true,@3);}"), "argument outside declared range"
    callback = ("fn f(a:u64[1..=10],b:u64,c:u64,d:u64)->u64{a} fn main()->unit{} "
                "model M{initial 0; actions 1; actors 1; step @f; reference f; invariant f;}")
    yield callback, "model callback requires unrestricted parameters"
    # Every reachable endpoint must stay possible. A too-narrow guard could
    # otherwise prove an invalid arithmetic operation or access safe.
    for symbol, op in OPS.items():
        for reverse in (True, False):
            test = f"4{symbol}x" if reverse else f"x{symbol}4"
            for arm in (True, False):
                values = [x for x in range(2, 7) if (op(4, x) if reverse else op(x, 4)) == arm]
                lo, hi = min(values), max(values)
                for invalid in (f"{lo + 1}..=6", f"0..={hi - 1}"):
                    check = "let @v:u64[" + invalid + "]=x;"
                    left, right = (check, "") if arm else ("", check)
                    source = f"fn f(x:u64[2..=6])->unit{{if {test}{{{left}}}else{{{right}}}}}"
                    yield source + "fn main()->unit{}", "binding outside declared range"
    yield crowded("@14"), "argument outside declared range"
    yield crowded("15") + "\nfn excess()->u64[1..=1]@{1}", "too many signature ranges"


def run(argv, expected=0):
    result = subprocess.run(argv, capture_output=True, timeout=40)
    assert result.returncode == expected, result
    return result


def verify(compiler, cpu, runners, folder, images):
    generated, expected = guards()
    cases = [
        ("timing", (HERE / "timing.oil").read_text(),
         b"1000\n10\n10\n25\n3000\n10\n100\n10\n20\n30\n"),
        ("guards", generated, expected),
        ("initializer", """
            fn only_zero(x:u64[0..=0])->u64[0..=0] { x }
            fn main()->unit needs{stdout} {
                let total = fold i in range(1) with a = if true {
                    let x = 8; let y = 4; 0
                } else { 0 } { print(only_zero(i)); wrap_add(a, 1) };
                print(total);
                let count = fold i in range(2) with n =
                    fold j in range(5) with m = 0 { wrap_add(m, 1) }
                { wrap_add(n, 1) };
                print(count)
            }
        """, b"0\n1\n7\n"),
        ("capacity", crowded("15"), b"15\n"),
        ("endpoints", f"""
            export fn max(x:u64[0..={MAX}])->u64[{MAX}..={MAX}] {{ {MAX} }}
            fn zero()->u64[0..=0] {{0}}
            fn main()->unit needs{{stdout}} {{
                let x:u64[{MAX}..={MAX}]=max(zero());
                print(x); print(x-{MAX}); print(zero()+{MAX})
            }}
        """, f"{MAX}\n0\n{MAX}\n".encode()),
    ]
    for name, source, wanted in cases:
        path = folder / f"{name}.oil"
        path.write_text(source)
        report = json.loads(run([*compiler, "check", "--json", path]).stdout)
        assert report["ok"], report
        for target in TARGETS:
            exe = folder / f"{name}-{cpu}-{target}"
            run([*compiler, "build", path, "-o", exe, "--target", target])
            assert images.setdefault((name, target), exe.read_bytes()) == exe.read_bytes()
            if target in runners:
                result = run([*runners[target], exe])
                assert result.stdout == wanted and not result.stderr, result

    path = folder / "invalid.oil"
    dest = folder / "invalid"
    for count, (marked, message) in enumerate(failures(), 1):
        source = marked.replace("@", "")
        where = marked.index("@")
        path.write_text(source)
        rejected = run([*compiler, "check", "--json", path], 2)
        diagnostic, = json.loads(rejected.stdout)["diagnostics"]
        assert diagnostic["message"] == message and diagnostic["byte"] == where, (marked[:250], diagnostic, where)
        if "outside declared range" in message or message == "empty integer range":
            assert diagnostic["code"] == "range", diagnostic
        result = run([*compiler, "build", path, "-o", dest], 2)
        assert not dest.exists() and not result.stdout and message.encode() in result.stderr, result
    print(f"Verified {cpu} compiler, both Linux builds, {len(expected.splitlines())} guard results "
          f"and {count} rejections. Executed {', '.join(runners)}")


if __name__ == "__main__":
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
    runners = {host: []}
    for target, env in zip(TARGETS, ("QEMU_X86_64", "QEMU_AARCH64")):
        if target != host and os.environ.get(env):
            runners[target] = [os.environ[env]]
    compilers = {cpu: [*runner, SEEDS / f"oil-{cpu}"] for cpu, runner in runners.items()}
    if len(sys.argv) > 1 or os.environ.get("OIL_SEED"):
        compilers = {host: [Path(sys.argv[1] if len(sys.argv) > 1 else os.environ["OIL_SEED"]).resolve()]}
    with tempfile.TemporaryDirectory() as temporary:
        images = {}
        for cpu, compiler in compilers.items():
            verify(compiler, cpu, runners, Path(temporary), images)
