"""Stage the Linux compiler and exercise native fixed arrays without oarray."""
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
FULL = ("fn full(a:[u64;8],b:[u64;8])->[u64;8]{" +
        "".join(f"let c{i}=b;" for i in range(6)) + "c5}")


def matrix(records):
    # Each slot crosses a call both ways. The seed's positional records
    # are an independent check of the actual register and stack layout.
    types, functions, body, output = [], [], [], []
    for n in range(1, 9):
        name = f"Row{n}"
        fields = ",".join(f"v{i}:u64" for i in range(n))
        if records:
            types.append(f"record {name}({fields});")
        ty = name if records else f"[u64;1+{n}-1]"
        left, right = (name + "(", ")") if records else ("[", "]")
        read = [f".v{i}" if records else f"[({i} + 8) % 8]" for i in range(n)]
        reverse = ",".join("a" + slot for slot in reversed(read))
        functions.append(f"fn rev{n}(a:{ty})->{ty}{{{left}{reverse}{right}}}")
        values = [MAX - n * 10 - i for i in range(n)]
        body.append(f"let a{n}=rev{n}({left}{','.join(map(str, values))},{right});")
        body.extend(f"print(a{n}{slot});" for slot in read)
        output.extend(reversed(values))
    program = "\n".join([*types, *functions, "fn main()->unit needs{stdout}{", *body, "}"])
    return program, "".join(f"{x}\n" for x in output).encode()


def invalid():
    # @ marks the diagnostic byte for check and both target builds.
    for length in (0, 9, MAX):
        yield f"fn f(x:[u64;@{length}])->unit{{}}", "array length must be 1..8", "range"
    for n in range(1, 9):
        yield f"fn f(x:[u64;{n}])->u64{{x[@({n}-1)+1]}}", "array index out of bounds", "range"
    for expr, message in [
        (f"@{MAX+1}", "integer overflow"), (f"({MAX}@+1)%2", "possible addition overflow"),
        ("0@-1+2", "possible underflow"), ("1@/0", "possible division by zero"),
        ("1@%0", "possible division by zero"), (f"({MAX}@*2)&1", "possible multiplication overflow"),
    ]:
        yield f"fn f()->[u64;{expr}]{{[1]}}", message, "range"
        yield f"fn f()->u64{{[1][{expr}]}}", message, "range"
    yield f"fn f()->u64{{[1][@{MAX}]}}", "array index out of bounds", "range"
    yield "fn f(i:u64)->u64{if i==0{[1][@i]}else{0}}", "unknown constant", "name"
    yield "fn f()->u64{let i=0;[1][@i]}", "unknown constant", "name"
    yield "fn f(i:u64)->[u64;@i]{[1]}", "unknown constant", "name"
    yield "fn f(x:u64)->u64{[x@+1,0][1]}", "possible addition overflow", "range"
    yield "fn f()->u64{[0,1][0]@+1}", "possible addition overflow", "range"
    yield "fn f()->u64{9@/[0,1][0]}", "possible division by zero", "range"
    yield "fn f(a:[u64;2])->u64{if a[0]>0{9@/a[1]}else{0}}", "possible division by zero", "range"
    yield "fn f()->unit{let @x:u8=[256,1][0];}", "binding outside declared range", "range"
    yield "fn f()->u64{[0,@cell(0)][0]}", "missing effect", "effect"
    yield ("fn f(b:bool)->unit{let a=[if b{let @r=ok(1);1}else{0},2];}",
           "discarded result (use it on every path or bind with let _discard_REASON)", "discarded-result")
    for element in ("true", "-1", '"text"', "[1]", "ok(0)", "some(1)"):
        yield f"fn f()->unit{{let a=[1,@{element}];}}", "array element must be u64", "check"
    for ty in ("bool", "u8", "i64", "[u64;1]"):
        yield f"fn f(a:[@{ty};2])->unit{{}}", "array element type must be u64", "check"
    for source, message in [
        ("fn f()->unit{let x=[@];}", "empty array literal"),
        ("fn f()->unit{let x=[1 @2];}", "expected , or ] in array literal"),
        ("fn f()->unit{let x=[1,2,3,4,5,6,7,8,@9];}", "array literal exceeds 8 elements"),
        ("fn f()->u64{[0][@-1]}", "expected constant expression"),
        ("fn f()->u64{[0][@cell(0)]}", "call in constant expression"),
        ("fn f()->u64{[0][1@<3]}", "expected unsigned constant operator"),
        ("fn f()->u64{1@[0]}", "expected an array"),
        ("fn f(a:[u64;1])->unit{a[0]@=1;}", "arrays are immutable"),
        ("fn f()->unit{let a:[u64;2]=[0]@;}", "binding type mismatch"),
        ("fn @f()->[u64;1]{0}", "return type mismatch"),
        ("fn @f()->u64{[0]}", "return type mismatch"),
        ("fn f()->unit{let a=if true{[1]}else{[1,2]}@;}", "branches have different types"),
        ("fn f()->unit{let x=fold i in range(2) with a=[0] {[1,2]}@;}", "fold type changed"),
        ("fn f()->bool{[1]==[1]@}", "invalid comparison"),
        ("fn f(a:[u64;1])->unit{} fn g()->unit{@f([0,1])}", "array argument mismatch"),
        ("record R(x:u64);fn f(a:R)->unit{} fn g()->unit{@f([0])}", "array argument mismatch"),
        ("fn f(a:result<@[u64;8],u64>)->unit{}", "invalid result payload type"),
        ("fn f(a:option<@[u64;1]>)->unit{}", "invalid option payload type"),
        ("enum E{A(@[u64;1])}", "invalid variant payload type"),
        ("fn f<T>(x:T)->T{x}fn g()->unit{let a=f(@[1]);}", "invalid type argument"),
        ("fn f(a:[u64;8],b:[u64;8],x:u64)->unit@{}", "too many argument slots"),
        (FULL.replace("c5}", "let @extra=0;c5}"), "too many local slots (limit 64)"),
        ("export fn f(a:[u64;1]@)->unit{}", "export requires scalar parameters"),
        ("export fn f()->[u64;1]@{[0]}", "export requires scalar return"),
        ("fn f()->unit{for i in range(2){let a=[1,if i==0{@break;0}else{1}];}}",
         "loop control with pending operands"),
        ("fn f(s:slice)->unit needs{native}{borrow v=s;let a=[0,match @slice_put(s,0,1)"
         "{ok(x){x}err(e){e}}];}", "cannot write to slice while borrowed"),
    ]:
        yield source, message, "check"


def rejections(compiler, folder, targets):
    cases = list(invalid())
    for i, (source, message, code) in enumerate(cases):
        path = folder / f"bad-{i}.oil"
        before, after = source.split("@")
        path.write_text(before + after + MAIN)
        check = run([*compiler, "check", "--json", *FLAGS, path], 2)
        issue, = json.loads(check.stdout)["diagnostics"]
        assert not check.stderr and (issue["message"], issue["code"], issue["byte"]) == (
            message, code, len(before)), (source, issue)
        for target in targets:
            dest = folder / f"bad-{i}-{target}"
            mapping = dest.with_suffix(".map")
            p = run([*compiler, "build", *FLAGS, "--map", mapping, path, "-o", dest,
                     "--target", target], 2)
            assert not p.stdout and p.stderr == f"{message} {len(before)}\n".encode(), p
            assert not dest.exists() and not mapping.exists()
    path = folder / "detail.oil"
    head = "fn f(a:[u64;2],b:[u64;1])->unit{}fn main()->unit{f([1,2],"
    bad = "[3,wrap_add(4,5),6]"
    path.write_text(head + bad + ")}")
    p = run([*compiler, "check", "--json", "--detail", path], 2)
    issue, = json.loads(p.stdout)["diagnostics"]
    assert (issue["code"], issue["argumentIndex"], issue["expectedType"], issue["actualType"],
            issue["byte"], issue["endByte"]) == ("call.type", 1, "[u64;1]", "[u64;3]",
                                                 len(head), len(head + bad)), issue
    return len(cases)


def verify(tmp):
    runners, targets = hosts()
    if "linux-x64" not in targets:
        raise SystemExit("Requires Linux x64 or ARM64")
    seed = [BOOT / "seeds" / f"oil-{next(iter(runners))}"]
    source = BOOT / "oil.oil"
    arrays, expected = matrix(False)
    (tmp / "arrays.oil").write_text(arrays)
    (tmp / "records.oil").write_text(matrix(True)[0])
    (tmp / "full.oil").write_text(FULL + "fn main()->unit needs{stdout}{"
                                  f"print(full([8,8,8,8,8,8,8,8],{WIDE})[7])}}")
    programs = {tmp / "arrays.oil": expected, tmp / "full.oil": b"7\n",
                HERE / "window.oil": f"10\n20\n30\n20\n{MAX}\n0\n2\n0\n7\n42\n".encode()}
    images = {}
    for target in targets:
        build(seed, source, tmp / target, target)
        control = tmp / f"records-{target}"
        build(seed, tmp / "records.oil", control, target)
        images["arrays", target] = control.read_bytes()
    for host, runner in runners.items():
        folder = tmp / host.split("-")[-1]
        folder.mkdir()
        compiler = [*runner, tmp / host]
        for target in targets:
            stage = folder / target
            build(compiler, source, stage, target)
            assert stage.read_bytes() == (tmp / target).read_bytes(), (host, target)
        for path, output in programs.items():
            check = run([*compiler, "check", "--json", "--all", *FLAGS, path])
            assert json.loads(check.stdout)["ok"] and not check.stderr, check
            for target in targets:
                for mode, flags in [("plain", []), ("strict", FLAGS), ("reachable", [*FLAGS, "--reachable"])]:
                    exe = folder / f"{path.stem}-{target}-{mode}"
                    run([*compiler, "build", *flags, path, "-o", exe, "--target", target])
                    data = exe.read_bytes()
                    assert images.setdefault((path.stem, target), data) == data, (path, host, target, mode)
                    if target == host:
                        p = run([*runner, exe])
                        assert p.stdout == output and not p.stderr, p
        count = rejections(compiler, folder, targets)
        print(f"{host} rebuilt both targets, ran {len(programs)} programs in three modes, "
              f"verified 36 slots against records, {count} rejections and detailed diagnostics")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
