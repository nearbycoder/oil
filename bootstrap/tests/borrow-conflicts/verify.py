"""Check strict parameter conflicts with temporary Linux compilers."""
from itertools import combinations
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

BOOT = Path(__file__).resolve().parents[2]
TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}
STRICT = "--strict-borrows"
ALIAS = "arguments alias during a borrow"
FOLD = "fold would alias a borrowed slice"
WRITE = "let _discard_write=slice_put(b,0,42);"
PROTECT = f"fn protect(a:slice,b:slice)->unit needs{{native}}{{borrow v=a;{WRITE}}}\n"
HELPERS = """fn first(a:slice,b:slice)->slice {a}
fn keep<T>(x:T)->T {x}
fn mutate(b:slice)->unit needs{native}{let _discard_write=slice_put(b,0,7);}
"""
START = "fn main()->unit needs{native}{let s=packed_slice(0,2);let t=packed_slice(4,2);"


def run(*command, status=0):
    proc = subprocess.run(command, capture_output=True, timeout=45)
    assert proc.returncode == status, proc
    return proc


def check(compiler, path, *flags, ok=True):
    result = run(*compiler, "check", "--json", *flags, path, status=0 if ok else 2)
    assert not result.stderr, result
    report = json.loads(result.stdout)
    assert report["ok"] is ok and report["schema"] == "oil.check.v1", report
    return report


def accepted():
    # A write before the loan, after its scope or in an alternative arm is safe.
    for body in [
        "borrow v=a;let n=slice_len(b);let _discard_read=slice_get(b,0);",
        "borrow v=a;borrow w=b;",
        WRITE,
        WRITE + "borrow v=a;",
        "if true {borrow v=a;};" + WRITE,
        "if true {borrow v=a;} else {" + WRITE + "}",
        "borrow v=if true {" + WRITE + "a} else {a};",
    ]:
        yield f"fn safe(a:slice,b:slice)->unit needs{{native}}{{{body}}}" + START + "safe(s,s)}"
    yield PROTECT + HELPERS + START + """
        protect(s,t);protect(t,s);mutate(s);
        protect(first(s,t),keep(t));
        protect(s,packed_slice(2,2));
        protect(packed_slice(2,2),s)
    }"""
    # Two independent loans in one body must not create cross-pairs.
    yield PROTECT + """
        fn two(a:slice,b:slice,c:slice,d:slice)->unit needs{native}{
            protect(a,b);protect(c,d)
        }
    """ + START + "two(s,t,t,s)}"
    # Starting the second argument cannot extend a loan in the first.
    yield PROTECT + HELPERS + START + "protect(if true {borrow v=s;s} else {s},if true {mutate(s);t} else {t})}"
    # The first iteration's distinct origins suffice for a one-trip fold.
    yield PROTECT + START + "let r=fold i in range(1) with x=t {protect(s,x);s};}"


def rejected():
    # @ marks the exact byte where the first static conflict is observable.
    for args in ["s,packed_slice(0,2)", "packed_slice(0,2),s"]:
        yield PROTECT + HELPERS + START + f"@protect({args})}}", "write overlaps borrowed slice"
    for args in ["s,s", "subslice(s,0,1),subslice(s,1,1)", "first(s,t),keep(s)",
                 "s,if true {t} else {s}", "if false {s} else {t},s",
                 "s,match ok(0){ok(n){t}err(e){s}}"]:
        yield PROTECT + HELPERS + START + f"@protect({args})}}", ALIAS
    for body in [
        "borrow v=b;mutate(a)",
        "let x=keep(a);borrow v=subslice(x,0,1);mutate(subslice(b,1,1))",
        "borrow v=first(a,b);mutate(b)",
        "borrow v=a;let y=keep(b);",
        "protect(b,a)",
        "let r=fold i in range(2) with x=packed_slice(8,1){protect(x,a);b};",
    ]:
        yield (PROTECT + HELPERS + f"fn relay(a:slice,b:slice)->unit needs{{native}}{{{body}}}"
               + START + "@relay(s,s)}"), ALIAS
    yield START + "@outer(s,s)}" + """
        fn outer(a:slice,b:slice)->unit needs{native}{middle(b,a)}
        fn middle(a:slice,b:slice)->unit needs{native}{protect(subslice(b,0,1),a)}
    """ + PROTECT, ALIAS
    yield START + "@relay(s,s)}" + """
        fn relay(a:slice,b:slice)->unit {pair(a,b)}
        fn pair(borrow x:slice,y:slice)->unit {}
    """, ALIAS
    yield ("record Box<T>(item:T);" + PROTECT +
           "fn relay(a:Box<slice>,b:slice)->unit needs{native}{protect(a.item,b)}" +
           START + "@relay(Box(s),s)}"), ALIAS
    yield (PROTECT + "fn relay(a:result<slice,u64>,b:slice)->unit needs{native}{"
           "match a {ok(x){protect(x,b)}err(e){}}}" + START + "@relay(ok(s),s)}"), ALIAS
    yield PROTECT + START + "let r=fold i in range(2) with @x=t {protect(s,x);s};}", FOLD
    yield PROTECT + START + "let r=fold i in range(2) with @x=t {protect(x,s);s};}", FOLD
    # The high origin bit must survive substitution through nested calls.
    pad = "".join(f"let p{i}=0;" for i in range(61))
    yield PROTECT + HELPERS + START + pad + "let x=packed_slice(8,2);@protect(keep(x),x)}", ALIAS
    # Ordered prefix, then graph scratch used by a callback and a forward call.
    yield PROTECT + START + "let x=apply(id,s);@protect(x,s)}" + """
        fn apply(f:fn(slice)->slice,v:slice)->slice{f(v)}
        fn id(x:slice)->slice{x}
    """, ALIAS


def parameter_pairs(compiler, path):
    # Check the complete matrix in batches below --all's 32-diagnostic limit.
    pairs = list(combinations(range(16), 2))
    params = ",".join(f"p{i}:slice" for i in range(16))
    locals_ = "".join(f"let x{i}=packed_slice({i},1);" for i in range(16))
    for start in range(0, len(pairs), 30):
        source = PROTECT + "fn main()->unit{}\n"
        errors = []
        for i, j in pairs[start:start + 30]:
            name = f"test_{i}_{j}"
            source += f"fn {name}({params})->unit needs{{native}}{{protect(p{j},p{i})}}\n"
            # All pairs except those touching i or j may alias. Test both endpoints.
            for k in [i, j]:
                args = ",".join("s" if n == k else "t" for n in range(16))
                source += f"fn good_{i}_{j}_{k}(s:slice,t:slice)->unit needs{{native}}{{{name}({args})}}\n"
            args = ",".join(f"x{i if n == j else n}" for n in range(16))
            source += f"fn bad_{i}_{j}()->unit needs{{native}}{{{locals_}"
            errors.append((ALIAS, len(source)))
            source += f"{name}({args})}}\n"
        path.write_text(source)
        check(compiler, path, "--must-use", "--all")
        report = check(compiler, path, STRICT, "--must-use", "--all", ok=False)
        assert [(d["message"], d["byte"]) for d in report["diagnostics"]] == errors, report
    return len(pairs)


def descriptor_limit(compiler, path):
    # Use every descriptor. Each wrapper reverses its arguments, and the
    # last caller must still see the constraint originating in protect.
    path.write_text("fn main()->unit{}")
    report = check(compiler, path)
    builtins = report["tokenSlots"] - report["tokens"] - 1
    rows = [PROTECT]
    callee = "protect"
    for i in range(16384 - builtins - 2):
        rows.append(f"fn step{i}(a:slice,b:slice)->unit needs{{native}}{{{callee}(b,a)}}\n")
        callee = f"step{i}"
    before = "".join(rows) + START
    path.write_text(before + f"{callee}(s,s)}}")
    issue, = check(compiler, path, STRICT, "--must-use", ok=False)["diagnostics"]
    assert (issue["message"], issue["byte"]) == (ALIAS, len(before)), issue


def images(compiler, runner, host, tmp, path):
    # A first conflict triggers ordering in strict mode. It must not
    # duplicate a source map entry or change any instructions.
    path.write_text(PROTECT + """
        fn main()->unit needs{native,stdout}{
            let s=packed_slice(0,2);
            let t=packed_slice(2,2);
            protect(s,t);
            match slice_get(t,0){ok(x){print(x)}err(e){print(e)}}
        }""")
    for target in TARGETS:
        output = []
        for mode in [[], [STRICT]]:
            dest = tmp / f"pass-{host}-{target}-{len(mode)}"
            side = dest.with_suffix(".map")
            run(*compiler, "build", *mode, "--must-use", "--map", side, path, "-o", dest, "--target", target)
            output.append((dest.read_bytes(), side.read_bytes()))
        assert output[0] == output[1], (host, target)
        if target == host:
            result = run(*runner, dest)
            assert result.stdout == b"42\n" and not result.stderr, result
    path.write_text(PROTECT + START + "protect(s,s)}")
    for target in TARGETS:
        dest = tmp / f"bad-{host}-{target}"
        mapping = dest.with_suffix(".map")
        result = run(*compiler, "build", STRICT, "--map", mapping, path, "-o", dest,
                     "--target", target, status=2)
        assert ALIAS.encode() in result.stderr and not dest.exists() and not mapping.exists(), result


def model_driver(compiler, runner, host, tmp, path):
    # The model driver orders a second graph. A callback in slot 8
    # places a nonzero mask over the old tick summary on this layout.
    path.write_text("""fn pair(borrow a:slice,b:slice)->unit{}
fn scope(a:slice,b:slice)->unit{pair(a,b)}
fn tick(s:u64,a:u64,i:u64,t:u64)->u64{s}
fn valid(s:u64)->bool{true}
fn cb(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64,t:fn(slice)->slice)->unit{}
model M{initial 0;actions 1;actors 1;step tick;reference tick;invariant valid;}
""")
    for flags in [("--all",), ("--must-use", "--all")]:
        assert check(compiler, path, STRICT, *flags) == check(compiler, path, *flags)
    outputs = []
    for mode in [[], [STRICT]]:
        dest = tmp / f"model-{host}-{len(mode)}"
        run(*compiler, "model", *mode, path, "-o", dest, "--target", host)
        outputs.append(dest.read_bytes())
    assert outputs[0] == outputs[1]
    report = json.loads(run(*runner, dest, "--steps", "2", "--runs", "4").stdout)
    assert report["ok"] and report["checkedSteps"] == 8, report


def verify(tmp):
    native = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
    seed = BOOT / "seeds" / f"oil-{native}"
    for target in TARGETS:
        run(seed, "build", BOOT / "oil.oil", "-o", tmp / target, "--target", target)
    good, bad = list(accepted()), list(rejected())
    path = tmp / "case.oil"
    for host, env in TARGETS.items():
        if host != native and not os.environ.get(env):
            continue
        runner = [] if host == native else [os.environ[env]]
        compiler = [*runner, tmp / host]
        for text in good:
            path.write_text(text)
            assert check(compiler, path, "--must-use", STRICT) == check(compiler, path, "--must-use"), text
        for marked, message in bad:
            before, after = marked.split("@")
            path.write_text(before + after)
            check(compiler, path, "--must-use")
            for flags in [(), ("--detail",), ("--must-use", "--all")]:
                report = check(compiler, path, STRICT, *flags, ok=False)
                issue, = report["diagnostics"]
                assert issue["message"] == message and issue["byte"] == len(before.encode()), (marked, issue)
        count = parameter_pairs(compiler, path)
        descriptor_limit(compiler, path)
        images(compiler, runner, host, tmp, path)
        model_driver(compiler, runner, host, tmp, path)
        print(f"{host} verified {len(good)} accepted, {len(bad)} strict rejections, "
              f"all {count} pairs, full descriptor table, both target images, maps and failures")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder))
