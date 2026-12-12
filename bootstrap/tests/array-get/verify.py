"""Exercise native checked reads on temporary Linux compilers and compare with oarray."""
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from const.verify import run
from generics.verify import build, hosts

STRICT = ["--must-use", "--strict-borrows"]
MAX = 2**64 - 1
SHOW = """fn show(r:result)->unit needs{stdout}{
    match r{ok(x){write("ok ");print(x)}err(i){write("err ");print(i)}}
}"""
FULL = ("fn full(a:[u64;8],b:[u64;8])->result{" +
        "".join(f"let c{i}=a;" for i in range(6)) + "array_get(c5,b[7])}")
DROP = "discarded result (use it on every path or bind with let _discard_REASON)"


def matrix():
    functions, body, output = [SHOW], [], []
    for n in range(1, 9):
        # Include both payload endpoints and indices whose low bits name valid slots.
        values = [0 if i == 0 else 2**63 + 10 * n + i for i in range(n - 1)] + [MAX]
        functions.append(f"fn read{n}(a:[u64;{n}],i:u64)->result{{array_get(a,i)}}")
        body.append(f"let a{n}={values};for i in range({n+1}){{show(read{n}(a{n},i))}};")
        output.extend(f"ok {v}\n" for v in values)
        output.append(f"err {n}\n")
        for index in (n, 2**32, 2**63 + n - 1, MAX):
            body.append(f"show(array_get(a{n},{index}));")
            output.append(f"err {index}\n")
    return "\n".join([*functions, "fn main()->unit needs{stdout}{", *body, "}"]), "".join(output).encode()


def programs(tmp):
    def source(name, text):
        path = tmp / f"{name}.oil"
        path.write_text(text)
        return path

    yield HERE / "read.oil", (f"10\n42\n30\n1\nok 42\n11\n22\n2\nerr 2\n10\n20\n30\nerr {MAX}\n"
                             f"20\nok 20\nerr {MAX}\n10\n42\n30\n2\n0\nok 30\n20\n20\n42\n").encode()
    yield BOOT / "tools/oarray/frame.oil", b"station 7 latest humidity 55%\nbad checksum\nchecksum 0 -> 49\n"
    text, output = matrix()
    yield source("matrix", text), output
    # All 16 parameter words and 64 local slots. Keep a prior argument on the stack.
    yield source("full", FULL + SHOW + """
        fn pair(x:u64,r:result)->unit needs{stdout}{print(x);show(r)}
        fn main()->unit needs{stdout}{
            let a=[10,11,12,13,14,15,16,17];
            pair(a[0],full(a,[0,0,0,0,0,0,0,6]));
            pair(a[7],array_get(a,match full(a,a){ok(x){x}err(e){e}}))
        }"""), b"10\nok 16\n17\nerr 17\n"
    # A receiver can jump before any fields have been saved. Leaking a single
    # stack word on either path through the fold would exhaust a normal stack.
    yield source("loop", SHOW + """
        fn main()->unit needs{stdout}{
            for i in range(3){
                show(array_get(if i==0{continue;[0]}else{[i]},0))
            };
            let total=fold i in range(2400000) with sum=0{
                match array_get([1,2,3,4,5,6,7,8],i%16){
                    ok(x){wrap_add(sum,x)}err(e){wrap_add(sum,e)}
                }
            };
            print(total)
        }"""), b"ok 1\nok 2\n19200000\n"
    yield source("effects", SHOW + """
        fn next()->u64 needs{native}{put_cell(0,wrap_add(cell(0),1))}
        fn main()->unit needs{native,stdout}{
            show(array_get([next(),next(),next()],next()%3));
            show(array_get([next()],next()));
            let _discard_trace=array_get([next()],next());
            print(cell(0))
        }"""), b"ok 2\nerr 6\n8\n"
    # The same declaration must win regardless of source order or matching arity.
    helper = "fn array_get(a:[u64;2],i:u64)->result{ok(a[1])}"
    main = "fn main()->unit needs{stdout}{show(array_get([1,42],2))}"
    yield source("forward", SHOW + main + helper), b"ok 42\n"
    yield source("prior", SHOW + helper + main), b"ok 42\n"
    yield source("callback", SHOW + """
        fn inc(n:u64)->u64{wrap_add(n,1)}
        fn apply(array_get:fn(u64)->u64)->u64{array_get(0)}
        fn main()->unit needs{stdout}{
            let array_get=[10,20];show(array_get(array_get,apply(inc)))
        }"""), b"ok 20\n"
    source("owner", "private fn array_get()->u64{0}fn other()->u64{array_get()}")
    yield source("private", "use owner;\n" + SHOW +
                 "fn main()->unit needs{stdout}{show(array_get([7],other()))}"), b"ok 7\n"


def invalid():
    # @ marks the diagnostic byte for the checker and both target builds.
    for args, message in [
        ("@)", "expected an array argument"),
        ("[1]@)", "expected array index argument"),
        ("[1],@)", "expected expression"),
        ("[1],0,@1)", "expected ) after array operation"),
        ("[1],0@;", "expected ) after array operation"),
    ]:
        yield f"fn f()->result{{array_get({args}}}", message, "check"
    for value in ("0", "true", "-1", '"text"', "ok(0)", "some(1)", "R(0)"):
        yield (f"record R(x:u64);fn f()->result{{array_get(@{value},0)}}",
               "expected an array", "check")
    for value in ("true", "-1", '"text"', "[0]", "ok(0)", "some(1)", "R(0)"):
        yield (f"record R(x:u64);fn f()->result{{array_get([0],@{value})}}",
               "array index must be u64", "check")
    for text, message in [
        ("fn f(i:i64)->result{array_get([0],@i)}", "array index must be u64"),
        ("fn f()->result{array_get([@],0)}", "empty array literal"),
        ("fn f()->result{array_get([0,1,2,3,4,5,6,7,@8],0)}", "array literal exceeds 8 elements"),
        ("fn f()->result{array_get([@true],0)}", "array element must be u64"),
        ("fn @f()->u64{array_get([0],0)}", "return type mismatch"),
        ("fn f()->unit{let x:result<bool,u64> = array_get([0],0)@;}", "binding type mismatch"),
        ("fn f()->u64{array_get([1],0)@[0]}", "expected an array"),
        ("fn f()->u64{let x=try array_get([1],0);x@}", "block containing try must return result"),
        ("fn f()->result<u64,bool>{let x=@try array_get([1],0);ok(x)}", "try error type mismatch"),
        ("fn f()->unit{let a=[1];a[0]@=1;}", "arrays are immutable"),
        (FULL.replace("array_get", "let @extra=0;array_get"), "too many local slots (limit 64)"),
        ("fn f(s:slice)->result needs{native}{borrow v=s;array_get([0],"
         "match @slice_put(s,0,1){ok(x){x}err(e){e}})}", "cannot write to slice while borrowed"),
    ]:
        yield text, message, "check"
    for jump in ("break", "continue"):
        yield ("fn f()->unit{for i in range(2){let r=array_get([0],if i==0{@" +
               jump + ";0}else{1});}}", "loop control with pending operands", "check")
    yield "fn f(i:u64)->u64{if i==0{[1][@i]}else{0}}", "unknown constant", "name"
    yield "fn f(i:u64)->[u64;1]{array_with([1],@i,0)}", "unknown constant", "name"
    yield "fn f()->u64{[1][@1]}", "array index out of bounds", "range"
    yield f"fn f()->result{{array_get([0],{MAX+1}@)}}", "integer overflow", "range"
    yield "fn f(i:u64)->result{array_get([0],i@+1)}", "possible addition overflow", "range"
    yield "fn f()->result{let x=try array_get([1],0);ok(1@/x)}", "possible division by zero", "range"
    yield "fn f()->result{array_get([1,@cell(0)],0)}", "missing effect", "effect"
    yield "fn f()->result{array_get([1],@cell(0))}", "missing effect", "effect"
    yield "fn f()->unit{@array_get([1],0);}", DROP, "discarded-result"
    yield "fn f()->unit{let @r=array_get([1],1);}", DROP, "discarded-result"
    yield "fn f(i:u64)->result{let @r=ok(1);let x=try array_get([0],i);r}", DROP, "discarded-result"
    yield ("fn f(i:u64)->unit{let @r=array_get([0],i);if i==0{match r{ok(x){}err(e){}}}}",
           DROP, "discarded-result")


def rejections(compiler, folder, targets):
    cases = list(invalid())
    for i, (source, message, code) in enumerate(cases):
        path = folder / f"bad-{i}.oil"
        before, after = source.split("@")
        path.write_text(before + after + "fn main()->unit{}")
        p = run([*compiler, "check", "--json", *STRICT, path], 2)
        issue, = json.loads(p.stdout)["diagnostics"]
        assert not p.stderr and (issue["message"], issue["code"], issue["byte"]) == (
            message, code, len(before)), (source, issue)
        for target in targets:
            dest = folder / f"bad-{i}-{target}"
            mapping = dest.with_suffix(".map")
            p = run([*compiler, "build", *STRICT, "--reachable", "--map", mapping,
                     path, "-o", dest, "--target", target], 2)
            assert not p.stdout and p.stderr == f"{message} {len(before)}\n".encode(), p
            assert not dest.exists() and not mapping.exists()
    # Without --must-use a local can be dropped, but a bare result still fails.
    path = folder / "unused.oil"
    path.write_text("fn main()->unit{let r=array_get([1],0);}")
    run([*compiler, "check", path])
    head = "fn main()->unit{array_get([1],0);"
    path.write_text(head + "}")
    p = run([*compiler, "check", "--json", path], 2)
    issue, = json.loads(p.stdout)["diagnostics"]
    assert (issue["message"], issue["byte"]) == ("unused expression", len(head)), issue
    path = folder / "detail.oil"
    head = "fn f(a:result<bool,u64>)->unit{match a{ok(x){}err(e){}}}fn main()->unit{f("
    bad = "array_get([1,2],wrap_add(3,4))"
    path.write_text(head + bad + ")}")
    p = run([*compiler, "check", "--json", "--detail", *STRICT, path], 2)
    issue, = json.loads(p.stdout)["diagnostics"]
    assert (issue["code"], issue["expectedType"], issue["actualType"], issue["byte"],
            issue["endByte"]) == ("call.type", "result<bool,u64>", "result", len(head), len(head + bad)), issue
    # A failed forward declaration still owns its calls during recovery.
    path = folder / "failed.oil"
    path.write_text("fn main()->unit{let v=array_get(1);}fn array_get(x:u64)->u64{unknown}")
    p = run([*compiler, "check", "--json", "--all", *STRICT, path], 2)
    issue, = json.loads(p.stdout)["diagnostics"]
    assert issue["message"] == "unknown binding", issue
    return len(cases)


def verify(tmp):
    runners, targets = hosts()
    if "linux-x64" not in targets:
        raise SystemExit("Requires Linux x64 or ARM64")
    good = list(programs(tmp))
    # oarray emits ordinary record helpers. Compile these independently with
    # the seed and require both paths to match the predicted tags and values.
    tool = tmp / "oarray"
    run([BOOT / "tools/oarray/build.sh", tool])
    lowered = {}
    for path, _ in good:
        if path.stem in ("matrix", "read", "effects", "frame"):
            p = run([tool], input=path.read_bytes())
            assert not p.stderr and b"OarrayGetU" in p.stdout and b"array_get(" not in p.stdout
            lowered[path] = tmp / f"lowered-{path.name}"
            lowered[path].write_bytes(p.stdout)
    images = {}
    for host, runner in runners.items():
        folder = tmp / host
        folder.mkdir()
        seed = [*runner, BOOT / "seeds" / f"oil-{host}"]
        for target in targets:
            build(seed, BOOT / "oil.oil", folder / target, target)
        compiler = [*runner, folder / host]
        for target in targets:
            stage = folder / f"stage-{target}"
            run([*compiler, "build", *STRICT, BOOT / "oil.oil", "-o", stage, "--target", target])
            data = stage.read_bytes()
            assert data == (folder / target).read_bytes() == images.setdefault(("oil", target), data)
        for path, output in good:
            check = run([*compiler, "check", "--json", "--all", *STRICT, path])
            assert json.loads(check.stdout)["ok"] and not check.stderr, check
            if path in lowered:
                control = folder / f"control-{path.stem}"
                run([*seed, "build", *STRICT, lowered[path], "-o", control, "--target", host])
                p = run([*runner, control])
                assert p.stdout == output and not p.stderr, p
            for target in targets:
                if path.stem in ("prior", "forward"):
                    control = folder / f"seed-{path.stem}-{target}"
                    build(seed, path, control, target)
                    data = control.read_bytes()
                    assert images.setdefault((path.stem, target), data) == data
                for mode, flags in [("plain", []), ("strict", STRICT), ("reachable", [*STRICT, "--reachable"])]:
                    exe = folder / f"{path.stem}-{target}-{mode}"
                    run([*compiler, "build", *flags, path, "-o", exe, "--target", target])
                    data = exe.read_bytes()
                    assert images.setdefault((path.stem, target), data) == data, (host, target, path, mode)
                    if target == host:
                        p = run([*runner, exe])
                        assert p.stdout == output and not p.stderr, p
        count = rejections(compiler, folder, targets)
        print(f"{host} rebuilt both targets, ran {len(good)} programs in three modes, "
              f"compared {len(lowered)} with oarray including all 36 slots, "
              f"verified {count} rejections, detail and recovery")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all checks are active")
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
