"""Exercise native collection iteration on Linux, including both loop exits."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from const.verify import run
from generics.verify import hosts

DROP = "discarded result (use it on every path or bind with let _discard_REASON)"
UNRESOLVED = "cannot prove helper write disjoint from borrowed slice"
CHECK = ["check", "--json", "--all", "--checked"]
MODES = {"plain": [], "checked": ["--checked"], "reachable": ["--checked", "--reachable"]}


def padding(count):
    return "".join(f"let pad{i}=0;" for i in range(count))


def matrix():
    # Start with short frame displacements, then place the last item in
    # live slot 63. The option tag and payload must advance together.
    functions = []
    lines = ["fn main()->unit needs{stdout}{"]
    expected = []
    for pad in (0, 52):
        lines.append("if true{" + padding(pad))
        for n in range(1, 9):
            values = [2**64 - (i + 1) * n for i in range(n)]
            source = ",".join(map(str, values))
            lines.append(f"for i,x in [{source}]{{let ix:u64[0..={n-1}]=i;write(ix);print(x)}};")
            expected.extend(f"{i}{value}" for i, value in enumerate(values))
        lines.append("};")
        for ty, payload, emit in [
            ("u64", ["0", "77", "42", "18446744073709551615"], "v"),
            ("bool", ["false", "true", "false", "true"], 'if v{"true"}else{"false"}'),
            ("bytes", ['"π"', '""', '"abc"', '"x"'], "v"),
        ]:
            if pad == 0:
                functions.append(f"fn show_{ty}(x:option<{ty}>)->unit needs{{stdout}}{{"
                                 f'match x{{some(v){{print({emit})}}none{{print("-")}}}}}}')
            for n in range(1, 5):
                # Supply a type even for an all-none array.
                name = f"visit_{ty}_{n}_{pad}"
                functions.append(f"fn {name}(a:[option<{ty}>;{n}])->unit needs{{stdout}}{{"
                                 + padding(max(0, pad - 2 * n))
                                 + f"for i,x in a{{write(i);show_{ty}(x)}}}}")
                for mask in range(1 << n):
                    values = []
                    for i, v in enumerate(payload[:n]):
                        present = mask & (1 << i)
                        values.append(f"some({v})" if present else "none")
                        expected.append(str(i) + (v.strip('"') if present else "-"))
                    lines.append(f"{name}([{','.join(values)}]);")
    return "\n".join(functions + lines + ["}"]), ("\n".join(expected) + "\n").encode()


def programs(tmp):
    path = HERE / "visits.oil"
    expected = path.with_suffix(".out").read_bytes()
    yield path, expected
    # The original osyntax translation remains a separate control.
    lowered = tmp / "lowered.oil"
    lowered.write_bytes(run([BOOT / "tools/osyntax/osyntax", path]).stdout)
    yield lowered, expected

    source, expected = matrix()
    matrix_file = tmp / "matrix.oil"
    matrix_file.write_text(source)
    yield matrix_file, expected

    proof = tmp / "proof.oil"
    proof.write_text("""
fn main()->unit needs{native,stdout}{
    let r=ok(42);
    for i,x in (if true{[12,34]}else{[0,1]}){
        if i==1{match r{ok(v){print(v)}err(e){print(e)}}}
    };
    for next in [apply(next,40)]{print(next)};
    let next=7;
    print(next);
    let text="B";
    for c in text{let small:u8=c;print(small+1)};
    let s=packed_slice(1,2);
    for c in subslice(s,2,1){print("invalid")};
    for c in slice(packed_slice(2,0)){print("empty")};
    for i,b in s{
        let small:u8=b;
        for inner in slice(packed_slice(3,1)){continue};
        touch(b);
        let copied=packed_set(3,small);
        if i==0{continue};
        print(copied);
        break
    };
    match slice_put(s,0,44){ok(v){print(v)}err(e){print(e)}};
    let last=packed_set(33554431,255);
    for b in slice(packed_slice(33554431,1)){let byte:u8=b;print(byte)};
    for b in slice(packed_slice(33554432,0)){print("past the end")};
    let total=fold i in range(3) with a=0 {
        for b in [1,2]{if b==1{continue};break};
        wrap_add(a,i)
    };
    print(total)
}
fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}
fn next(x:u64)->u64{wrap_add(x,1)}
fn touch(n:u64)->unit needs{native}{let stored=packed_set(5,n);}
""")
    yield proof, b"42\n41\n7\n67\n0\n44\n255\n3\n"


def invalid():
    for body, message, code in [
        ("for i,@i in [1]{}", "duplicate loop binding", "check"),
        ("for i,x in @range(2){}", "range takes one loop binding", "check"),
        ("for x in @bytes(){}", "expected collection argument", "check"),
        ("for x in @bytes([1]){}", "bytes loop requires bytes", "check"),
        ('for x in @slice("x"){}', "slice loop requires a slice", "check"),
        ("for x in @12{}", "expected an array, bytes or slice", "check"),
        ("for x in [1]@;", "expected a loop body", "check"),
        ("for x in [@x]{}", "unknown binding", "name"),
        ("for i,x in [1]{};let z=@i;", "unknown binding", "name"),
        ("let x=1;for i,@x in [1]{}", "shadowed binding", "name"),
        ("for i,x in [1,2]{let @n:u64[0..=0]=i;}", "binding outside declared range", "range"),
        ("for x in [1]{let n=x@+1;}", "possible addition overflow", "range"),
        ("for x in [1]{2}@", "for requires unit", "check"),
        ("for x in [1]{let @r=ok(x);continue}", DROP, "discarded-result"),
        ('let @r=ok(0);for x in ""{match r{ok(n){}err(e){}}}', DROP, "discarded-result"),
        ("for x in [1]{for y in [0,if true{@break;1}else{2}]{}}",
         "loop control with pending operands", "check"),
        ("for x in [1]{let a=fold i in range(1) with n=0{@break;0};}",
         "loop control cannot cross fold", "check"),
        ("for b in slice(packed_slice(1,2)){let z=@packed_set(1,b);}",
         "write overlaps borrowed slice", "check"),
        ("for b in slice(packed_slice(1,2)){let z=@packed_set(cell(0),b);}",
         "cannot prove write disjoint from borrowed slice", "check"),
        ("let s=packed_slice(0,2);for b in s{let _discard_write=@slice_put(s,1,b);}",
         "cannot write to slice while borrowed", "check"),
        ("borrow v=packed_slice(1,2);for b in slice(v){break};let z=@packed_set(1,2);",
         "write overlaps borrowed slice", "check"),
        ("for b in slice(packed_slice(0,2)){for c in slice(packed_slice(2,1)){};"
         "let z=@packed_set(1,b);}", "write overlaps borrowed slice", "check"),
        (padding(53) + "for @x in [some(99),none,some(11),some(22)]{}",
         "too many local slots (limit 64)", "check"),
    ]:
        yield "fn main()->unit needs{native}{" + body + "}", message, code
    yield "fn main()->unit{for b in @slice(packed_slice(0,1)){}}", "missing effect", "effect"
    # An unknown helper byte can still be valid even on a conditional
    # path. A possible write through the helper must respect the loan.
    helper = "fn touch(n:u64)->unit needs{native}{let stored=packed_set(5,n);}"
    for body in [
        "for c in slice(packed_slice(5,1)){@touch(c)}",
        "borrow v=packed_slice(5,1);for i in range(2){@touch(i)}",
        "borrow v=packed_slice(5,1);if true{@touch(cell(0))}",
    ]:
        yield "fn main()->unit needs{native}{" + body + "}" + helper, UNRESOLVED, "check"
    callback = "fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}"
    yield ("fn main()->unit{for i,main in [1]{let v=apply(@main,i);}}" + callback,
           "callback type mismatch", "check")
    yield ("fn main()->unit{for main in [apply(@main,1)]{}}" + callback,
           "recursive call cycle", "name")


def reject(compiler, targets, folder, number, marked, message, code):
    before, after = ("// π\r\n" + marked).encode().split(b"@")
    path = folder / f"reject-{number}.oil"
    path.write_bytes(before + after)
    if message == UNRESOLVED:
        legacy = run([*compiler, "check", "--json", "--must-use", "--strict-borrows", path])
        assert json.loads(legacy.stdout)["ok"], legacy
    check = run([*compiler, *CHECK, path], 2)
    issue, = json.loads(check.stdout)["diagnostics"]
    assert not check.stderr and (issue["code"], issue["message"], issue["byte"]) == (
        code, message, len(before)), (marked, issue)
    assert issue["file"] == str(path) and issue["line"] == 2
    assert issue["column"] == len(before) - before.rfind(b"\n")
    for target in targets:
        exe = folder / f"reject-{number}-{target}"
        side = exe.with_suffix(".map")
        p = run([*compiler, "build", "--checked", "--map", side, path, "-o", exe, "--target", target], 2)
        assert not p.stdout and p.stderr == f"{message} {len(before)}\n".encode(), (marked, p)
        assert not exe.exists() and not side.exists()


def verify(tmp, seeds):
    runners, targets = hosts()
    if "linux-x64" not in targets:
        raise SystemExit("requires a Linux host")
    good, bad, images = list(programs(tmp)), list(invalid()), {}
    for host, runner in runners.items():
        folder = tmp / host
        folder.mkdir()
        oil = seeds / f"oil-{host}"
        compiler = [*runner, oil]
        print(host, hashlib.sha256(oil.read_bytes()).hexdigest(), *CHECK, "build", MODES)
        for path, output in good:
            checked = run([*compiler, *CHECK, path])
            assert json.loads(checked.stdout)["ok"] and not checked.stderr, checked
            for target in targets:
                for mode, flags in MODES.items():
                    exe = folder / f"{path.stem}-{target}-{mode}"
                    p = run([*compiler, "build", *flags, path, "-o", exe, "--target", target])
                    assert not p.stdout and not p.stderr, p
                    key = (path, target, mode == "reachable")
                    image = exe.read_bytes()
                    assert images.setdefault(key, image) == image, (host, key, mode)
                    if target == host:
                        result = run([*runner, exe])
                        assert result.stdout == output and not result.stderr, (path, result, output)
        for number, case in enumerate(bad):
            reject(compiler, targets, folder, number, *case)
        print(f"{host} ran {len(good)} programs in three modes and verified {len(bad)} rejections")

    mac = seeds / "oil-macos-arm64"
    if "linux-arm64" in runners and mac.is_file():
        sys.path.insert(0, str(BOOT / "targets/macos"))
        from verify_shared import execute

        runner = runners["linux-arm64"]
        compiler = mac.read_bytes()
        for path, expected in good:
            exe = tmp / f"{path.stem}-macos"
            checked = execute(tmp, runner, compiler, [*CHECK, path])
            assert checked.returncode == 0 and json.loads(checked.stdout)["ok"], checked
            built = execute(tmp, runner, compiler, ["build", "--checked", path, "-o", exe])
            assert built.returncode == 0 and not built.stderr, built
            result = execute(tmp, runner, exe.read_bytes())
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
        print(f"macos-arm64 {hashlib.sha256(compiler).hexdigest()} --checked "
              f"ran {len(good)} programs through the Linux ARM64 adapter")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [SEEDS_DIRECTORY]")
    seeds = Path(sys.argv[1]) if len(sys.argv) == 2 else BOOT / "seeds"
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory), seeds)
