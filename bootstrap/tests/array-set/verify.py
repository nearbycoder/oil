"""Compare native checked array updates with predicted copies and oarray lowering."""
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
DROP = "discarded result (use it on every path or bind with let _discard_REASON)"
WIDE = "result<[u64;7],u64>"
# 16 argument words plus two tags, two unwrapped arrays and four tagged copies.
FULL = f"""fn full(left:{WIDE},i:u64,right:{WIDE},v:u64)->{WIDE}{{
    let a=match left{{ok(x){{x}}err(e){{[e,e,e,e,e,e,e]}}}};
    let b=try right;
    let r0=array_set(a,i,wrap_add(b[6],v));
    let r1=r0;let r2=r1;let r3=r2;r3
}}"""


def matrix():
    functions, body, lines = [], [], []
    for n in range(1, 8):
        row = [2**63 + 10 * n + j for j in range(n)]
        result = f"result<[u64;1+{n}-1],u64>"
        fields = "".join(f"print(b[{j}]);" for j in range(n))
        functions.append(f"fn put{n}(a:[u64;{n}],i:u64,v:u64)->{result}{{array_set(a,i,v)}}")
        # A later local must not overwrite any of the match payload's slots.
        functions.append(f"""fn show{n}(r:{result})->unit needs{{stdout}}{{
            match r{{ok(b){{let tag="ok ";write(tag);{fields}}}err(e){{write("err ");print(e)}}}}
        }}""")
        body.append(f"let a{n}={row};for i in range({n+1}){{"
                    f"show{n}(put{n}(a{n},i,if i%2==0{{{MAX}}}else{{0}}))}};")
        for i in range(n):
            copy = row.copy()
            copy[i] = 0 if i % 2 else MAX
            lines.append("ok " + "\n".join(map(str, copy)))
        lines.append(f"err {n}")
        # Literal misses include indices that would wrap to hits if scaled first.
        for i in (n, 2**32, 2**63 + n - 1, MAX):
            body.append(f"show{n}(array_set(a{n},{i},0));")
            lines.append(f"err {i}")
        body.append(f"show{n}(ok(a{n}));")
        lines.append("ok " + "\n".join(map(str, row)))
    text = "\n".join([*functions, "fn main()->unit needs{stdout}{", *body, "}"])
    return text, ("\n".join(lines) + "\n").encode()


def programs(tmp):
    def source(name, text):
        path = tmp / f"{name}.oil"
        path.write_text(text)
        return path

    yield HERE / "update.oil", (f"ABCIV! ok 10 42 30\nABCIV err {MAX}\nABCIABCIV! ok 10 20 {MAX}\n"
                                f" ok 10 20 30\n ok 10 20 30\n err {MAX}\n").encode()
    text, output = matrix()
    yield source("matrix", text), output
    yield source("full", FULL + f"""
        fn show(r:{WIDE})->unit needs{{stdout}}{{
            match r{{ok(a){{print(a[0]);print(a[3]);print(a[6])}}err(e){{print(e)}}}}
        }}
        fn main()->unit needs{{stdout}}{{
            let a=[1,2,3,4,5,6,7];
            show(full(array_set(a,0,11),3,array_set(a,6,40),2));
            show(full(err(9),6,ok(a),1));
            show(full(ok(a),0,array_set(a,{MAX},5),2))
        }}"""), f"11\n42\n7\n9\n9\n8\n{MAX}\n".encode()
    yield source("effects", """
        fn next()->u64 needs{native}{put_cell(0,wrap_add(cell(0),1))}
        fn main()->unit needs{native,stdout}{
            match array_set([next(),next()],next()%2,next()){
                ok(a){print(a[0]);print(a[1])}err(e){print(e)}
            };
            match array_set([next()],next(),next()){ok(a){print(a[0])}err(e){print(e)}};
            let _discard_trace=array_set([next()],next(),next());
            print(cell(0))
        }"""), b"1\n4\n6\n10\n"
    # Propagate the first failing index across a fold and into a plain result.
    yield source("fold", """
        fn fill(n:u64)->result<[u64;3],u64>{
            fold i in range(n) with r=ok([0,0,0]){
                let a=try r;
                array_set(a,i,wrap_add(i,10))
            }
        }
        fn read(n:u64)->result{let a=try fill(n);array_get(a,2)}
        fn main()->unit needs{stdout}{
            for n in range(6){match read(n){ok(x){print(x)}err(e){write("err ");print(e)}}}
        }"""), b"0\n0\n0\n12\nerr 3\nerr 3\n"
    # A receiver can jump before saving any operands. Leaking a word on
    # either path in the fold would exhaust a normal stack.
    yield source("stack", """
        fn main()->unit needs{stdout}{
            for i in range(3){
                match array_set(if i==0{continue;[0]}else{[i]},0,42){
                    ok(a){print(a[0])}err(e){print(e)}
                }
            };
            let total=fold i in range(2400000) with sum=0{
                match array_set([1,2,3,4,5,6,7],(i%2)*7,9){
                    ok(b){wrap_add(sum,b[0])}err(e){wrap_add(sum,e)}
                }
            };
            print(total)
        }"""), b"42\n42\n19200000\n"
    helper = "fn array_set(a:[u64;2],i:u64,x:u64)->u64{wrap_add(a[1],x)}"
    main = "fn main()->unit needs{stdout}{print(array_set([1,2],99,40))}"
    yield source("forward", main + helper), b"42\n"
    yield source("prior", helper + main), b"42\n"
    yield source("callback", """
        fn inc(x:u64)->u64{wrap_add(x,1)}
        fn apply(array_set:fn(u64)->u64)->u64{array_set(41)}
        fn main()->unit needs{stdout}{
            let array_set=[1];match array_set(array_set,0,apply(inc)){ok(a){print(a[0])}err(e){print(e)}}
        }"""), b"42\n"
    source("owner", "private fn array_set()->u64{42}fn other()->u64{array_set()}")
    yield source("private", """use owner;
        fn main()->unit needs{stdout}{
            match array_set([1],0,other()){ok(a){print(a[0])}err(e){print(e)}}
        }"""), b"42\n"


def invalid():
    # @ marks the diagnostic byte for check and both target builds.
    for args, message in [
        ("@)", "expected an array argument"),
        ("[1]@)", "expected array index argument"),
        ("[1],@)", "expected expression"),
        ("[1],0@)", "expected replacement element"),
        ("[1],0,@)", "expected expression"),
        ("[1],0,2,@3)", "expected ) after array operation"),
        ("[1],0,2@;", "expected ) after array operation"),
        ("@[1,2,3,4,5,6,7,8],0,9)", "array_set result supports at most 7 elements"),
    ]:
        yield f"fn f()->unit{{let r=array_set({args};}}", message, "check"
    for value in ("true", "-1", '"text"', "ok(0)", "some(1)", "R(0)"):
        start = "record R(x:u64);fn f()->unit{let r=array_set("
        yield start + f"@{value},0,1);}}", "expected an array", "check"
        yield start + f"[1],@{value},1);}}", "array index must be u64", "check"
        yield start + f"[1],0,@{value});}}", "array replacement type mismatch", "check"
    for pair in ("@[u64;8],u64", "@[u64;1],bool", "@[u64;1],u8", "[u64;1],@u64[0..=1]",
                 "u64,@[u64;1]", "@[u64;1],[u64;1]"):
        yield f"fn f(r:result<{pair}>)->unit{{}}", "invalid result payload type", "check"
    for n in (0, 9):
        yield f"fn f()->result<[u64;@{n}],u64>{{err(0)}}", "array length must be 1..8", "range"
    for text, message in [
        ("fn f()->unit{let r=array_set(@0,0,1);}", "expected an array"),
        ("fn f(a:[u64;8])->unit{let r=array_set(@a,8,1);}", "array_set result supports at most 7 elements"),
        ("fn f()->unit{let r=array_set([0],@[0],1);}", "array index must be u64"),
        ("fn f(i:i64)->unit{let r=array_set([0],0,@i);}", "array replacement type mismatch"),
        ("fn f()->unit{let r=array_set([0],0,@[1]);}", "array replacement type mismatch"),
        ("fn f()->unit{let r=array_set([@true],0,1);}", "array element must be u64"),
        ("fn f(r:result<[@i64;2],u64>)->unit{}", "array element type must be u64"),
        ("fn f(r:option<@[u64;1]>)->unit{}", "invalid option payload type"),
        ("enum E{A(@[u64;1])}", "invalid variant payload type"),
        ("fn @f()->result{array_set([1],0,2)}", "return type mismatch"),
        ("fn @f()->result<[u64;2],u64>{array_set([1],0,2)}", "return type mismatch"),
        ("fn f()->result<[u64;2],u64>{ok(@[1])}", "result payload type mismatch"),
        ("fn f()->result<[u64;2],u64>{err(@[1,2])}", "result payload type mismatch"),
        ("fn f()->unit{let r:result<[u64;2],u64>=array_set([0],0,1)@;}", "binding type mismatch"),
        ("record R(x:u64);fn f()->unit{let r:result<R,u64>=array_set([0],0,1)@;}", "binding type mismatch"),
        ("fn f()->u64{array_set([1],0,2)@[0]}", "expected an array"),
        ("fn f()->unit{let a=if true{array_set([1],0,2)}else{array_get([1],0)}@;}", "branches have different types"),
        ("fn f()->u64{let a=try array_set([1],0,2);a[0]@}", "block containing try must return result"),
        ("fn f()->result<u64,bool>{let a=@try array_set([1],0,2);ok(a[0])}", "try error type mismatch"),
        ("fn use_it(r:result<[u64;2],u64>)->result<[u64;2],u64>{r}"
         "fn f()->unit{let r=@use_it(array_set([1],0,2));}", "result argument mismatch"),
        ("fn f<T>(r:result<T,u64>)->result<T,u64>{r}"
         "fn g()->unit{let r=f(@array_set([1],0,1));}", "invalid type argument"),
        ("export fn f(r:result<[u64;1],u64>@)->unit{}", "export requires scalar parameters"),
        ("export fn f()->result<[u64;1],u64>@{ok([1])}", "export requires scalar return"),
        (f"fn f(a:{WIDE},b:{WIDE},c:[u64;3])->unit@{{}}", "too many argument slots"),
        (FULL.replace(";r3", ";let @extra=0;r3"), "too many local slots (limit 64)"),
        ("fn f(s:slice)->unit needs{native}{borrow v=s;let r=array_set([0],1,"
         "match @slice_put(s,0,1){ok(x){x}err(e){e}});}", "cannot write to slice while borrowed"),
        ("fn f()->unit{let r=@array_set([1],0,2);}fn array_set(a:[u64;1])->u64{a[0]}", "invalid arguments"),
    ]:
        yield text, message, "check"
    for jump in ("break", "continue"):
        expr = f"if i==0{{@{jump};0}}else{{1}}"
        for args in (f"[0],{expr},1", f"[0],0,{expr}"):
            yield ("fn f()->unit{for i in range(2){let r=array_set(" + args + ");}}",
                   "loop control with pending operands", "check")
    for args in ("[@cell(0)],0,1", "[0],@cell(0),1", "[0],1,@cell(0)"):
        yield f"fn f()->unit{{let r=array_set({args});}}", "missing effect", "effect"
    yield "fn f(i:u64)->unit{let r=array_set([0],i@+1,0);}", "possible addition overflow", "range"
    yield "fn f()->unit{let r=array_set([1],1,1@/0);}", "possible division by zero", "range"
    yield f"fn f()->unit{{let r=array_set([1],{MAX+1}@,0);}}", "integer overflow", "range"
    yield "fn f()->unit{@array_set([1],0,2);}", DROP, "discarded-result"
    yield "fn f()->unit{let @r=array_set([1],0,2);}", DROP, "discarded-result"
    yield "fn f()->result{let @r=ok(1);let a=try array_set([1],0,2);r}", DROP, "discarded-result"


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
    path = folder / "detail.oil"
    head = "fn f(r:result<[u64;2],u64>)->unit{match r{ok(a){}err(e){}}}fn main()->unit{f("
    bad = "array_set([1,2,3],0,wrap_add(40,2))"
    path.write_text(head + bad + ")}")
    p = run([*compiler, "check", "--json", "--detail", *STRICT, path], 2)
    issue, = json.loads(p.stdout)["diagnostics"]
    assert (issue["code"], issue["expectedType"], issue["actualType"], issue["byte"], issue["endByte"]) == (
        "call.type", "result<[u64;2],u64>", "result<[u64;3],u64>", len(head), len(head + bad)), issue
    # Do not reinterpret a failed forward declaration as the intrinsic.
    path = folder / "failed.oil"
    path.write_text("fn main()->unit{let v=array_set(1);}fn array_set(x:u64)->u64{unknown}")
    p = run([*compiler, "check", "--json", "--all", *STRICT, path], 2)
    issue, = json.loads(p.stdout)["diagnostics"]
    assert issue["message"] == "unknown binding", issue
    return len(cases)


def verify(tmp):
    runners, targets = hosts()
    if "linux-x64" not in targets:
        raise SystemExit("Requires Linux x64 or ARM64")
    good = list(programs(tmp))
    # Compile oarray's record helpers with the seed as an independent control.
    tool = tmp / "oarray"
    run([BOOT / "tools/oarray/build.sh", tool])
    lowered = {}
    for path, _ in good:
        if path.stem in ("update", "matrix", "effects", "fold", "full"):
            p = run([tool], input=path.read_bytes())
            assert not p.stderr and b"fn OarraySetU" in p.stdout and b"array_set(" not in p.stdout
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
              f"compared {len(lowered)} with oarray including all 28 slots, "
              f"verified {count} rejections, detail and recovery")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all checks are active")
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
