"""Exercise native array_with on temporary Linux compilers."""
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from const.verify import run
from generics.verify import build, hosts

FLAGS = ["--must-use", "--strict-borrows"]
MAX = 2**64 - 1
MAIN = "fn main()->unit{}"
WIDE = "[0,1,2,3,4,5,6,7]"
FULL = ("fn full(c0:[u64;8],b:[u64;8])->[u64;8]{" +
        "".join(f"let c{i+1}=array_with(c{i},{i},b[{7-i}]);" for i in range(6)) +
        "array_with(c6,6,array_with(b,7,c0[7])[7])}")


def lines(values):
    return "".join(f"{x}\n" for x in values).encode()


def matrix(computed):
    # Keep an entire first argument live. Both operands of the second
    # return full products in the same registers, including for width 8.
    functions, body, output = ["const N:u64=8;"], [], []
    for n in range(1, 9):
        ty = f"[u64;{n}]"
        fields = "".join(f"print({arg}[{i}]);" for arg in ("old", "new") for i in range(n))
        functions.append(f"fn copy{n}(a:{ty})->{ty}{{a}}")
        functions.append(f"fn show{n}(old:{ty},new:{ty})->unit needs{{stdout}}{{{fields}}}")
        base = [MAX - n * 10 - i for i in range(n)]
        other = [2**63 + n * 10 + i for i in range(n)]
        body.append(f"let a{n}={base};")
        for i in range(n):
            index = f"(N * 2 + {i}) % N" if computed else str(i)
            body.append(f"show{n}(a{n},array_with(copy{n}(a{n}),{index},copy{n}({other})[{i}]));")
            output.extend(base + base[:i] + [other[i]] + base[i + 1:])
    source = "\n".join([*functions, "fn main()->unit needs{stdout}{", *body, "}"])
    return source, lines(output)


def programs(tmp):
    def source(name, body):
        path = tmp / f"{name}.oil"
        path.write_text(body)
        return path

    yield HERE / "copy.oil", lines([10, 20, 30, 40, 40, 20, 20, 50, 60, 60, 70, 30, 110, 42, 40, 7])
    for computed in (False, True):
        text, output = matrix(computed)
        yield source("computed" if computed else "literal", text), output
    # All 16 parameter words and all 64 slots, with a nested replacement.
    yield source("full", FULL + "fn main()->unit needs{stdout}{"
                 f"let a=full([10,11,12,13,14,15,16,17],{WIDE});" +
                 "".join(f"print(a[{i}]);" for i in range(8)) + "}"), lines([7, 6, 5, 4, 3, 2, 17, 17])
    # A jump is safe during the receiver or a width-one replacement.
    # A leaked word per fold iteration would grow the stack by several MiB.
    yield source("loop", """fn main()->unit needs{stdout}{
        for i in range(3){
            let x=array_with(if i==0{continue;[0]}else{[1]},0,if i==2{break;2}else{3});
            print(x[0])
        };
        let row=fold i in range(1100000) with a=[0,1,2,3,4,5,6,7]{
            array_with(a,3,wrap_add(a[3],1))
        };
        print(row[3])
    }"""), b"3\n1100003\n"
    # These calls already worked with the original seed. A declaration
    # must win even when its name and arity match the new operation.
    helper = "fn array_with(a:[u64;2],i:u64,v:u64)->[u64;2]{[v,i]}"
    main = "fn main()->unit needs{stdout}{let i=5;print(array_with([1,2],i,42)[0])}"
    yield source("forward", main + helper), b"42\n"
    yield source("prior", helper + main), b"42\n"
    yield source("constant", "const array_with:u64=19;fn main()->unit needs{stdout}{print(array_with)}"), b"19\n"
    source("owner", "private fn array_with()->u64{8} fn other()->u64{array_with()}")
    yield source("private", "use owner;\nfn main()->unit needs{stdout}{print(array_with([1],0,other())[0])}"), b"8\n"


def invalid():
    # @ marks the precise diagnostic byte in both check and build.
    for n in range(1, 9):
        yield (f"fn f(a:[u64;{n}])->[u64;{n}]{{array_with(a,@({n}-1)+1,0)}}",
               "array index out of bounds", "range")
    for expr, message in [
        (f"@{MAX}", "array index out of bounds"), (f"@{MAX+1}", "integer overflow"),
        (f"({MAX}@+1)%2", "possible addition overflow"), ("0@-1+2", "possible underflow"),
        (f"({MAX}@*2)&1", "possible multiplication overflow"),
        ("1@/0", "possible division by zero"), ("1@%0", "possible division by zero"),
    ]:
        yield f"fn f()->unit{{let x=array_with([1],{expr},2);}}", message, "range"
    for value in ("true", "-1", '"text"', "0", "ok(0)", "some(1)", "R(0)"):
        yield f"record R(x:u64);fn f()->unit{{let x=array_with(@{value},0,2);}}", "expected an array", "check"
    for value in ("true", "-1", '"text"', "[0]", "ok(0)", "some(1)", "R(0)"):
        yield (f"record R(x:u64);fn f()->unit{{let x=array_with([1],0,@{value});}}",
               "array replacement type mismatch", "check")
    for args, message in [
        ("@)", "expected an array argument"),
        ("[1]@)", "expected array index argument"),
        ("[1],@-1,2)", "expected constant expression"),
        ("[1],@cell(0),2)", "call in constant expression"),
        ("[1],1@<2,2)", "expected unsigned constant operator"),
        ("[1],0@)", "expected replacement element"),
        ("[1],0,@)", "expected expression"),
        ("[1],0,2,@3)", "expected ) after array operation"),
    ]:
        yield f"fn f()->unit{{let x=array_with({args};}}", message, "check"
    for text, message in [
        ("fn @f()->[u64;2]{array_with([0],0,1)}", "return type mismatch"),
        ("fn f()->unit{let a:u64=array_with([0],0,1)@;}", "binding type mismatch"),
        ("fn f()->unit{array_with([0],0,1)[0]@=2;}", "arrays are immutable"),
        ("fn f()->unit{array_with([0],0,2);@}", "unused expression"),
        ("fn f()->unit{let a=fold i in range(2) with v=[1]{array_with([1,2],0,i)}@;}", "fold type changed"),
        ("fn f(a:[u64;2])->unit{}fn g()->unit{@f(array_with([0],0,1))}", "array argument mismatch"),
        (FULL.replace("array_with(c6,6", "let @extra=0;array_with(c6,6"), "too many local slots (limit 64)"),
        ("fn f(s:slice)->unit needs{native}{let a=s;borrow v=s;let x=array_with([0,1],1,"
         "match @slice_put(a,0,1){ok(x){x}err(e){e}});}", "cannot write to slice while borrowed"),
    ]:
        yield text, message, "check"
    for key in ("break", "continue"):
        yield ("fn f()->unit{for i in range(2){let a=array_with([0,1],1,if i==0{@" +
               key + ";0}else{1});}}", "loop control with pending operands", "check")
    yield "fn f(i:u64)->unit{if i==0{let a=array_with([0],@i,1);}}", "unknown constant", "name"
    yield "fn f()->unit{let k=0;let x=array_with([0],@k,1);}", "unknown constant", "name"
    yield "fn f()->unit{let a=array_with([@cell(0)],0,1);}", "missing effect", "effect"
    yield "fn f()->unit{let a=array_with([0],0,@cell(0));}", "missing effect", "effect"
    yield "fn f(x:u64)->unit{let a=array_with([0],0,x@+1);}", "possible addition overflow", "range"
    yield "fn f()->u64{9@/array_with([0],0,1)[0]}", "possible division by zero", "range"
    yield ("fn f()->unit{let x=array_with([0],0,if true{let @r=ok(1);0}else{1});}",
           "discarded result (use it on every path or bind with let _discard_REASON)", "discarded-result")


def rejections(compiler, folder, targets):
    cases = list(invalid())
    for i, (source, message, code) in enumerate(cases):
        path = folder / f"bad-{i}.oil"
        before, after = source.split("@")
        path.write_text(before + after + MAIN)
        report = run([*compiler, "check", "--json", *FLAGS, path], 2)
        issue, = json.loads(report.stdout)["diagnostics"]
        assert not report.stderr and (issue["message"], issue["code"], issue["byte"]) == (
            message, code, len(before)), (source, issue)
        for target in targets:
            dest = folder / f"bad-{i}-{target}"
            mapping = dest.with_suffix(".map")
            p = run([*compiler, "build", *FLAGS, "--map", mapping, path, "-o", dest,
                     "--target", target], 2)
            assert not p.stdout and p.stderr == f"{message} {len(before)}\n".encode(), p
            assert not dest.exists() and not mapping.exists()
    path = folder / "detail.oil"
    head = "fn f(a:[u64;1])->unit{}fn main()->unit{f("
    bad = "array_with([1,2],0,wrap_add(3,4))"
    path.write_text(head + bad + ")}")
    p = run([*compiler, "check", "--json", "--detail", path], 2)
    issue, = json.loads(p.stdout)["diagnostics"]
    assert (issue["code"], issue["expectedType"], issue["actualType"], issue["byte"],
            issue["endByte"]) == ("call.type", "[u64;1]", "[u64;2]", len(head), len(head + bad)), issue
    # A failed user declaration still owns its callers during recovery.
    path = folder / "failed.oil"
    path.write_text("fn main()->unit{let v=array_with(1);}fn array_with(x:u64)->u64{unknown}")
    p = run([*compiler, "check", "--json", "--all", path], 2)
    issue, = json.loads(p.stdout)["diagnostics"]
    assert issue["message"] == "unknown binding", issue
    return len(cases)


def verify(tmp):
    runners, targets = hosts()
    if "linux-x64" not in targets:
        raise SystemExit("Requires Linux x64 or ARM64")
    source = BOOT / "oil.oil"
    good = list(programs(tmp))
    images = {}
    for host, runner in runners.items():
        seed = [*runner, BOOT / "seeds" / f"oil-{host}"]
        folder = tmp / host
        folder.mkdir()
        for target in targets:
            build(seed, source, folder / target, target)
            for path, _ in good:
                if path.stem in ("prior", "forward", "constant"):
                    dest = folder / f"seed-{path.stem}-{target}"
                    build(seed, path, dest, target)
                    data = dest.read_bytes()
                    assert data == images.setdefault((path.stem, target), data), (host, target, path)
        compiler = [*runner, folder / host]
        for target in targets:
            stage = folder / f"stage-{target}"
            build(compiler, source, stage, target)
            data = stage.read_bytes()
            assert data == (folder / target).read_bytes() == images.setdefault(("oil", target), data)
        for path, output in good:
            check = run([*compiler, "check", "--json", "--all", *FLAGS, path])
            assert json.loads(check.stdout)["ok"] and not check.stderr, check
            for target in targets:
                for mode, flags in [("plain", []), ("strict", FLAGS), ("reachable", [*FLAGS, "--reachable"])]:
                    exe = folder / f"{path.stem}-{target}-{mode}"
                    run([*compiler, "build", *flags, path, "-o", exe, "--target", target])
                    data = exe.read_bytes()
                    name = "literal" if path.stem == "computed" else path.stem
                    assert data == images.setdefault((name, target), data), (host, target, path, mode)
                    if host == target:
                        p = run([*runner, exe])
                        assert p.stdout == output and not p.stderr, p
        count = rejections(compiler, folder, targets)
        print(f"{host} rebuilt both targets, ran {len(good)} programs in three modes, "
              f"verified all 36 updates, {count} rejections, detail and recovery")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
