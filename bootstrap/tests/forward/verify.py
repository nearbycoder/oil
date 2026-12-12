"""Exercise forward references in the native Linux Oil compiler."""
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGETS = {"x64": 62, "arm64": 183}  # ELF e_machine
DEPTH = 4096


def chain(last):
    # This exceeds the parser's 512 frames but fits an 8 MiB runtime
    # stack, even with ARM64's 1,024-byte local area per call.
    return ("fn main()->unit needs{stdout}{print(c0())}\n" +
            "".join(f"fn c{i}()->u64{{wrap_add(c{i+1}(),1)}}\n"
                    for i in range(DEPTH - 1)) +
            f"fn c{DEPTH-1}()->u64{{{last}}}")


def programs():
    # More than 70,000 open parentheses across the dependency walk, while
    # every individual function stays below the expression nesting bound.
    nested = "".join(f"fn f{i}()->u64{{" + "(" * 101 + f"f{i+1}()" + ")" * 101 + "}\n"
                     for i in range(700))
    yield "deep-groups", [
        "fn main()->unit needs{stdout}{print(f0())}\n" + nested + "fn f700()->u64{42}"
    ], 702, b"42\n"

    # Repeated edges to a shared leaf, branches in both directions and a
    # local right alongside a function of the same name.
    yield "diamond", [
        """fn main()->unit needs{stdout}{
            let right = select_side(true);
            print(right);
            print(select_side(false));
            print(wrap_add(left(),right()))
        } // } fn ghost() { main()""",
        "",
        """fn select_side(flag:bool)->u64{if flag {left()} else {right()}}
           fn left()->u64{wrap_add(leaf(),leaf())}""",
        """export fn leaf()->u64{11}
           fn right()->u64{wrap_add(leaf(),1)}""",
    ], 5, b"22\n12\n34\n"

    yield "guards", [
        """fn main()->unit needs{stdout,native}{
            while pending() { advance() };
            let n = fold i in range(cell(0)) with total=0 {
                wrap_add(total,divide(i))
            };
            print(n)
        }""",
        """fn pending()->bool needs{native}{cell(0)<4}
           fn advance()->unit needs{native}{let n=put_cell(0,wrap_add(cell(0),1));}
           fn divide(d:u64)->u64{if d==0 {fallback()} else {identity(12/d)}}""",
        "fn fallback()->u64{7} fn identity(x:u64)->u64{x}",
    ], 6, b"29\n"

    yield "signature", [
        """fn main()->unit needs{stdout}{
            print(choose(label(),enabled(),view(),answer(),5,6,7,8,9,10,11,12,13,14,15,16))
        }""",
        """fn choose(label:bytes,enabled:bool,view:slice,answer:result,
                     e:u64,f:u64,g:u64,h:u64,i:u64,j:u64,k:u64,l:u64,m:u64,n:u64,o:u64,p:u64)
                     ->u64 needs{stdout}{
            print(label);
            print(slice_len(view));
            match answer {
                ok(value){if enabled {wrap_add(value,wrap_add(h,p))} else {0}}
                err(code){code}
            }
        }""",
        """fn label()->bytes{"} fn main() { //"}
           fn enabled()->bool{true}
           fn view()->slice{packed_slice(0,9)}
           fn answer()->result{ok(18)}""",
    ], 6, b"} fn main() { //\n9\n42\n"

    yield "handlers", [
        """fn main()->unit needs{stdout}{
            let request = defer(start,input());
            let plan = recover(and_then(request,next),fallback);
            print("ready");
            report(run(plan,true));
            report(run(plan,false))
        }
        fn dormant()->unit{let unused=defer(next,0);}""",
        """fn input()->u64 needs{stdout}{print("input");41}
           fn report(r:result)->unit needs{stdout}{
               match r {ok(n){print(n)} err(e){print("failed")}}
           }""",
        """fn start(v:u64,s:bool)->result{if s{ok(v&255)}else{err(7)}}
           fn next(v:u64,s:bool)->result needs{stdout}{print("next");ok((v&255)+1)}
           fn fallback(v:u64,s:bool)->result needs{stdout}{print("fallback");ok(v&255)}""",
    ], 7, b"input\nready\nnext\n42\nfallback\n7\n"

    # widget0018 and widget0102 share a bucket. widget0284 shares print1's.
    yield "collisions", [
        "fn main()->unit needs{stdout}{print(widget0018());print(widget0102());print(widget0284())}",
        "fn widget0018()->u64{wrap_sub(widget0102(),84)}",
        "fn widget0102()->u64{102} fn widget0284()->u64{284}",
    ], 4, b"18\n102\n284\n"

    # Distinguish a final argument that names a local from a handler name,
    # and control flow with parentheses from calls to functions named alike.
    yield "names", [
        """fn main()->unit needs{stdout}{
            let main=3;
            let input=range(wrap_add(2,main));
            let plan=and_then(defer(if,input),while);
            match run(plan,true){ok(n){print(n)} err(e){print(e)}}
        }""",
        """fn range(n:u64)->u64{fold i in range(n) with total=0{wrap_add(total,1)}}
           fn if(n:u64,s:bool)->result{if (s){ok(n&255)} else {err(7)}}
           fn while(n:u64,s:bool)->result{while (false){};ok(n&255)}""",
    ], 4, b"5\n"

    # try(...) is a call in a fold initializer. Only let binds with try.
    yield "try-call", [
        """fn main()->unit needs{stdout}{
            let r=fold i in range(1) with state=try(7){state};
            match r{ok(n){print(n)} err(e){print("failed")}}
        }""",
        "fn try(n:u64[1..=9])->result{let x=try (ok(n));ok(x)}",
    ], 2, b"7\n"

    yield "deep", [chain("1")], DEPTH + 1, f"{DEPTH}\n".encode()


def rejections():
    # @ marks the expected diagnostic byte. An empty file, final comment
    # without a newline and UTF-8 on the error line distinguish coordinates.
    prefix = ['// π\r\nfn other()->unit{} // fn missing(){}', ""]
    for name, call, definition, message, code in [
        ("missing", "@missing()", "fn missing2()->unit{}", "unknown function", "name"),
        ("binding", "@later", "fn later()->u64{2}", "unknown binding", "name"),
        ("arity", "@later(1)", "fn later()->u64{2}", "invalid arguments", "check"),
        ("type", "@later(true)", "fn later(n:u64)->u64{n}", "invalid arguments", "check"),
        ("effect", "@later()", "fn later()->unit needs{stdout}{print(1)}", "missing effect", "effect"),
        ("branches", "if false{later()}else{1}@", "fn later()->bool{true}",
         "branches have different types", "check"),
    ]:
        app = 'fn main()->unit{\n let text="λ"; let x=' + call + ";\n}"
        yield name, [*prefix, app, definition], message, code

    yield "guard-scope", [
        "fn main()->unit{let n=divide(3);}",
        "fn divide(d:u64)->u64{if d>0{let k=identity(6/d);};identity(6@/d)}",
        "fn identity(n:u64)->u64{n}",
    ], "possible division by zero", "range"
    yield "argument-range", [
        "fn main()->unit{let n=shift(@amount());}",
        "fn shift(n:u64[0..=7])->u64{n+1} fn amount()->u64[8..=9]{8}",
    ], "argument outside declared range", "range"

    action = "fn action(n:u64,s:bool)->result{ok(1)}"
    other = "fn other(n:u64,s:bytes)->result{ok(2)}"
    output = "fn output(n:u64,s:bool)->result needs{stdout}{print(n);ok(1)}"
    for name, expr, handlers, message, code in [
        ("service", "and_then(defer(action,0),other)@", action + other,
         "mismatched service", "check"),
        ("run-effects", "run(recover(defer(action,0),output),true)@", action + output,
         "missing effect for run", "effect"),
    ]:
        yield name, ["fn main()->unit{let x=" + expr + ";}", handlers], message, code

    yield "duplicate", [
        "fn main()->unit{let x=widget0018();}",
        "fn widget0018()->u64{18} fn widget0102()->u64{102}",
        "fn widget0018@()->u64{0}",
    ], "duplicate function", "check"
    yield "collision-miss", [
        "fn main()->unit{let x=@widget1181();}",
        "fn widget0018()->u64{18} fn widget0102()->u64{102}",
    ], "unknown function", "name"
    # Edge lookup stops at the compiled prefix. Duplicate checks must
    # still reach it through a colliding name in the pending suffix.
    yield "prefix-duplicate", [
        "fn widget0018()->u64{18} fn main()->unit{let x=widget0102();}",
        "fn widget0102()->u64{widget0018()} fn widget0018@()->u64{0}",
    ], "duplicate function", "check"

    # The unresolved call forces header scanning through the malformed suffix.
    caller = "fn main()->unit{later()}"
    yield "bad-body-end", [
        caller, 'fn later()->unit needs{stdout}{let x="}"; // }\n@',
    ], "incomplete program", "check"
    yield "bad-close-brace", [
        caller, "fn later()->unit needs{stdout} @}",
    ], "unexpected closing brace", "check"
    yield "bad-close-paren", [
        caller, "fn later()->unit{@)}",
    ], "expected expression", "check"

    cycle = "recursive call cycle"
    # The first call closes a cycle even though its sibling is declared first.
    yield "bad-dfs-order", [
        caller, "fn later()->unit{first();second()}",
        "fn second()->unit{later()} fn first()->unit{@later()}",
    ], cycle, "name"
    # An outer recover and 62 groups put the inner recover at depth 64. Its
    # bit must survive the descent through defer(action,n) in the next word.
    yield "bad-handler-cycle", [
        "fn main()->unit{let p=defer(step,1);}",
        "fn step(n:u64,s:bool)->result{let p=recover(" + "(" * 62 +
        "recover(defer(action,n),@step)" + ")" * 62 + ",action);ok(1)}",
        action,
    ], cycle, "name"
    yield "self", ["fn main()->unit{@main()}"], cycle, "name"
    yield "mutual", [
        *prefix, "fn main()->unit{a()} fn a()->unit{b()}",
        'fn b()->unit{\n let x="λ"; @a()\n}',
    ], cycle, "name"
    yield "unused", [
        "fn main()->unit{} fn a()->unit{b()} fn b()->unit{c()} fn c()->unit{if false{@a()}}",
    ], cycle, "name"
    yield "deferred", [
        "fn main()->unit{let x=run(defer(first,1),false);}",
        "fn first(n:u64,s:bool)->result{second(n,s)}",
        "fn second(n:u64,s:bool)->result{let plan=defer(@first,n);ok(0)}",
    ], cycle, "name"
    for op in ("and_then", "recover"):
        yield op, [
            "fn main()->unit{}",
            f"fn step(n:u64,s:bool)->result{{let plan={op}(defer(action,n),@step);ok(0)}}",
            action,
        ], cycle, "name"
    yield "deep-cycle", [chain("@c2048()")], cycle, "name"


def run(argv, status=0):
    proc = subprocess.run(argv, capture_output=True, timeout=30)
    assert proc.returncode == status, proc
    return proc


def sources(folder, name, parts):
    paths = []
    for i, part in enumerate(parts):
        path = folder / f"{name} {i}.oil"
        path.write_bytes(part.encode())
        paths.append(path)
    return paths


def check(compiler, paths, ok):
    result = run([*compiler, "check", "--json", *paths], 0 if ok else 2)
    assert not result.stderr, result
    report = json.loads(result.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is ok, report
    return report


def accept(folder, compilers, runners, name, parts, count, expected):
    paths = sources(folder, name, parts)
    merged = "\n".join(parts)
    single = sources(folder, name + "-merged", [merged])
    images = {}
    for cpu, compiler in compilers.items():
        report = check(compiler, paths, True)
        assert report["diagnostics"] == [] and report["count"] == count, report
        assert report["sourceBytes"] == len(merged.encode()), report
        for target, machine in TARGETS.items():
            exe = folder / f"{name}-{cpu}-{target}"
            result = run([*compiler, "build", *paths, "-o", exe, "--target", "linux-" + target])
            assert not result.stdout and not result.stderr, result
            image = exe.read_bytes()
            assert int.from_bytes(image[18:20], "little") == machine, exe
            if target == cpu:
                assert report["imageBytes"] == len(image), report
            if target in images:
                assert image == images[target], exe
                continue
            images[target] = image
            again = folder / f"{name}-{target}-merged"
            run([*compiler, "build", *single, "-o", again, "--target", "linux-" + target])
            assert again.read_bytes() == image, again
            if target in runners:
                actual = run([*runners[target], exe])
                assert actual.stdout == expected and not actual.stderr, actual
    return images


def check_order(folder, compilers, runners):
    # Visit a call before its arguments, then finish disconnected roots in source order.
    parts = Path(__file__).with_name("graph-order.oil").read_text().strip().split("\n\n")
    seed, main, unused, fallback, finish, show, origin, start, combine, other, step = parts
    ordered = [seed, step, start, combine, origin, finish, fallback, show, main, other, unused]
    expected = b"finish\n42\nfallback\n7\n"
    forward = accept(folder, compilers, runners, "graph-forward", parts, len(parts), expected)
    direct = accept(folder, compilers, runners, "graph-direct", ordered, len(parts), expected)
    assert forward == direct, "DFS postorder differs from direct compilation"


def reject(folder, compilers, name, parts, message, code):
    assert sum(part.count("@") for part in parts) == 1
    index = next(i for i, part in enumerate(parts) if "@" in part)
    before = parts[index].split("@")[0].encode()
    paths = sources(folder, name, [part.replace("@", "") for part in parts])
    combined = sum(p.stat().st_size + 1 for p in paths[:index]) + len(before)
    expected = dict(file=str(paths[index]), byte=len(before), combinedByte=combined,
                    line=before.count(b"\n") + 1, column=len(before.rsplit(b"\n", 1)[-1]) + 1,
                    code=code, message=message)
    for compiler in compilers.values():
        report = check(compiler, paths, False)
        assert report["diagnostics"] == [expected], (report, expected)
        for target in TARGETS:
            dest = folder / f"{name}-invalid-{target}"
            result = run([*compiler, "build", *paths, "-o", dest, "--target", "linux-" + target], 2)
            assert not dest.exists() and not result.stdout, result
            assert result.stderr == f"{message} {combined}\n".encode(), result


def verify():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    guest, key = ("arm64", "QEMU_AARCH64") if host == "x64" else ("x64", "QEMU_X86_64")
    runners = {host: []}
    if os.environ.get(key):
        runners[guest] = [os.environ[key]]
    else:
        print(f"Skipping linux-{guest} execution (set {key} to enable)")
    if os.environ.get("OIL_SEED"):
        compilers = {host: [Path(os.environ["OIL_SEED"]).resolve()]}
    else:
        compilers = {cpu: [*runner, ROOT / "seeds" / f"oil-linux-{cpu}"]
                     for cpu, runner in runners.items()}
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        check_order(folder, compilers, runners)
        for case in programs():
            accept(folder, compilers, runners, *case)
        for case in rejections():
            reject(folder, compilers, *case)
    print(f"Verified forward calls for both Linux targets, execution on {', '.join(runners)}, "
          f"compilers on {', '.join(compilers)}")


if __name__ == "__main__":
    verify()
