"""Build and exercise the callback prototype with local Linux compiler stages."""
import json
import os
import platform
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from forward.verify import TARGETS, accept, reject, run, sources
from multi.verify import check

APPLY = "fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}"
IDENTITY = "fn identity(x:u64)->u64{x}"


def programs():
    for name, count, output in [
        ("apply", 5, b"42\n42\n42\n"),
        ("mixed", 10, b"answer\n42\n7\nsum\nready\n7\n"),
        ("stack", 4, b"3000000\n18446744073709551607\n"),
    ]:
        yield name, [(HERE / f"{name}.oil").read_text()], count, output

    # The receiver precedes the unresolved call. Restart this header with
    # both a callback and a range after ordering its two dependencies.
    yield "restart", [
        APPLY,
        "fn relay(f:fn(u64)->u64,n:u8)->u64{apply(later,apply(f,n))}",
        "fn main()->unit needs{stdout}{print(relay(identity,41))}",
        IDENTITY + "fn later(n:u64)->u64{wrap_add(n,1)}",
    ], 5, b"42\n"

    # A compiled receiver, a direct call with the same initial, then a
    # different receiver in the pending suffix. Its callback parameter
    # hides the function f even though its body calls no receiver.
    yield "initials", [
        "fn _run(x:u64,f:fn(u64)->u64)->u64{f(x)}",
        "fn main()->unit needs{stdout}{print(bridge(1))}",
        "fn bridge(n:u64)->u64{let v=_regular(n);_run(v,target)}",
        "fn _regular(n:u64)->u64{relay(identity,n)}",
        "fn relay(f:fn(u64)->u64,x:u64)->u64{f(x)}",
        "fn f(x:u64)->u64{relay(identity,x)}",
        "fn target(x:u64)->u64{wrap_add(x,41)}" + IDENTITY,
    ], 8, b"42\n"

    # Neither the parameter named f, nor the local named main in a scalar
    # position, may create a cycle. The second callback follows nested
    # expressions, including a comma in a type annotation.
    yield "names", [
        """fn main()->unit needs{stdout}{
            let main=21;
            print(use_it(identity,main,if true{let r:result<u64,bytes>=ok(1);main}else{0},plus))
        }
        fn use_it(f:fn(u64)->u64,x:u64,y:u64,g:fn(u64,u64)->u64)->u64{g(apply(f,x),f(y))}
        fn f(x:u64)->u64{use_it(identity,x,x,plus)}""",
        APPLY + IDENTITY + "fn plus(a:u64,b:u64)->u64{wrap_add(a,b)}",
    ], 6, b"42\n"

    # Operand evaluation can have effects in the receiver. Indirect calls
    # must preserve left-to-right order and the surrounding expression.
    yield "evaluation", [
        """fn main()->unit needs{stdout}{
            print(wrap_add(1,ordered(diff)));
            print(slice_len(view(trim,packed_slice(0,7))))
        }
        fn ordered(f:fn(u64,u64)->u64)->u64 needs{stdout}{f(mark(45),mark(4))}
        fn mark(x:u64)->u64 needs{stdout}{print(x);x}
        fn diff(x:u64,y:u64)->u64{wrap_sub(x,y)}
        fn view(f:fn(slice)->slice,s:slice)->slice{f(s)}
        fn trim(s:slice)->slice{subslice(s,1,3)}"""
    ], 6, b"45\n4\n42\n3\n"

    # Sixteen scalar operands, then a receiver with fifteen two-word
    # values following its callback. Both need long x64 frame displacements.
    args = ",".join(f"p{i}:u64" for i in range(16))
    sig = ",".join(["u64"] * 16)
    values = ",".join(map(str, range(16)))
    results = ",".join(f"r{i}:result" for i in range(15))
    payloads = ",".join(f"ok({i})" for i in range(15))
    yield "width", [
        f"fn main()->unit needs{{stdout}}{{print(wide(diff,{payloads}));print(last({values.rsplit(',', 1)[0]},identity))}}",
        f"fn wide(f:fn({sig})->u64,{results})->u64{{match r14{{ok(n){{wrap_add(n,f({values}))}} err(e){{e}}}}}}",
        f"fn diff({args})->u64{{wrap_sub(p15,p0)}}",
        f"fn last({args.rsplit(',', 1)[0]},f:fn(u64)->u64)->u64{{f(p14)}}", IDENTITY,
    ], 5, b"29\n14\n"

    # Account for the hidden result tag and the transitive callback bit in
    # the deferred recovery's stack adjustment, including a record payload.
    yield "recovery", [
        """record Pair(a:u64,b:u64);
        fn main()->unit needs{stdout}{
            let plan=recover(defer(start,21),repair);
            match run(plan,true){ok(n){print(n)} err(p){print(p.a)}}
        }
        fn start(n:u64,s:bool)->result<u64,Pair>{err(Pair(n,n))}
        fn repair(p:Pair,s:bool)->result<u64,Pair>{ok(apply(twice,p.a))}
        fn twice(n:u64)->u64{wrap_add(n,n)}""", APPLY,
    ], 5, b"42\n"

    # A simple ADR would stop reaching the target beyond 1 MiB on ARM64.
    yield "distance", [
        IDENTITY + 'fn padding()->bytes{"' + "x" * 1_100_000 + '"}' + APPLY +
        "fn main()->unit needs{stdout}{print(apply(identity,42))}"
    ], 4, b"42\n"


def rejections():
    # @ marks the exact byte expected by both check and build.
    # No receiver call in either body. Only a 513th opening delimiter
    # can fail during callback indexing, before DFS reports main's cycle.
    deep = "fn deep()->u64{" + "(" * 512
    yield "depth-limit", [
        "fn main()->unit{@main()}", deep + "1" + ")" * 512 + "}", APPLY,
    ], "recursive call cycle", "name"
    yield "depth-over", [
        "fn main()->unit{main()}", deep + "@(1)" + ")" * 512 + "}", APPLY,
    ], "nesting limit", "check"

    for name, target, message, code in [
        ("effect", "fn target(x:u64)->u64 needs{stdout}{print(x);x}", "callback must be pure", "effect"),
        ("unused-effect", "fn target(x:u64)->u64 needs{native}{x}", "callback must be pure", "effect"),
        ("arity", "fn target()->u64{1}", "callback type mismatch", "check"),
        ("parameter", "fn target(x:bool)->u64{1}", "callback type mismatch", "check"),
        ("result", "fn target(x:u64)->bool{true}", "callback type mismatch", "check"),
        ("generic", "fn target<T>(x:T)->T{x}", "callback type mismatch", "check"),
        ("narrow", "fn target(x:u8)->u64{x}", "callback requires unrestricted parameters", "check"),
        ("range", "fn target(x:u64[1..=9])->u64{9/x}", "callback requires unrestricted parameters", "check"),
        ("unknown", "", "unknown function", "name"),
        ("transitive", "fn target(x:u64)->u64{helper(x)} fn helper(x:u64)->u64{apply(identity,x)}",
         "callback target depends on callbacks", "check"),
        ("deferred", "fn target(x:u64)->u64{let p=defer(helper,x);x}"
         "fn helper(n:u64,s:bool)->result{ok(apply(identity,n))}", "callback target depends on callbacks", "check"),
    ]:
        yield name, ["fn main()->unit needs{stdout,native}{print(apply(@target,0))}",
                     APPLY, IDENTITY, target], message, code

    for name, source, message in [
        ("address", "let x=apply(@4194304,1);", "expected callback name"),
        ("computed", "let x=apply(@identity(1),2);", "expected callback name"),
        ("shadow", "let identity=42;let x=apply(@identity,0);", "callback type mismatch"),
        ("builtin", "let x=apply(@len,0);", "callback requires a user function"),
        ("intrinsic", "let x=apply(@wrap_add,0);", "callback requires a user function"),
        ("missing", "let x=@apply();", "invalid arguments"),
        ("excess", "let x=@apply(identity,1,2);", "invalid arguments"),
    ]:
        yield name, [APPLY, IDENTITY, "fn main()->unit{" + source + "}"], message, "check"

    for name, source, message, code in [
        ("cycle", "fn loop(x:u64)->u64{apply(@loop,x)}", "recursive call cycle", "name"),
        ("mutual", "fn a(x:u64)->u64{apply(b,x)} fn b(x:u64)->u64{apply(@a,x)}", "recursive call cycle", "name"),
        ("self", "fn a(f:fn()->unit)->unit{@a(f)}", "recursive call cycle", "name"),
        ("short", "fn a(f:fn(u64)->u64)->u64{@f()}", "invalid callback arguments", "check"),
        ("long", "fn a(f:fn(u64)->u64)->u64{@f(1,2)}", "invalid callback arguments", "check"),
        ("wrong", "fn a(f:fn(u64)->u64)->u64{@f(true)}", "invalid callback arguments", "check"),
        ("loan", "fn a(f:fn(slice)->u64,borrow view:slice)->u64{@f(view)}", "invalid callback arguments", "check"),
        ("forward", "fn a(f:fn(bool)->u64)->u64{apply(@f,1)}", "callback type mismatch", "check"),
        ("escape", "fn a(f:fn()->u64)->u64{@f}", "callback requires a call or callback parameter", "check"),
        ("alias", "fn a(f:fn()->unit)->unit{let x=@f;}", "callback requires a call or callback parameter", "check"),
        ("handler", "fn a(f:fn()->unit)->unit{let p=defer(@f,0);}", "callback cannot be a deferred handler", "check"),
        ("sig-range", "fn a(f:fn(@u8)->u64)->unit{}", "expected unrestricted callback scalar", "check"),
        ("sig-return", "fn a(f:fn()->@u64[1..=2])->unit{}", "expected unrestricted callback scalar", "check"),
        ("sig-effect", "fn a(f:fn()->unit @needs{stdout})->unit{}", "callback must be pure", "effect"),
        ("sig-unit", "fn a(f:fn(@unit)->unit)->unit{}", "expected unrestricted callback scalar", "check"),
        ("sig-product", "fn a(f:fn(@result)->unit)->unit{}", "expected unrestricted callback scalar", "check"),
        ("sig-nested", "fn a(f:fn(@fn()->unit)->unit)->unit{}", "unknown type", "check"),
        ("reserved", "fn a(@if:fn()->unit)->unit{}", "reserved callback name", "check"),
        ("target-loan", "fn a(f:fn(slice)->unit)->unit{} fn b(borrow s:slice)->unit{} fn c()->unit{a(@b)}",
         "callback type mismatch", "check"),
        ("sig-generic", "fn a<T>(f:fn(@T)->u64,x:T)->unit{}", "expected unrestricted callback scalar", "check"),
        ("sig-arity", "fn a(f:fn(" + "u64," * 16 + "@u64)->unit)->unit{}", "too many callback parameters", "check"),
        ("export", "export fn a(f:fn()->unit@)->unit{}", "export requires scalar parameters", "check"),
        ("return", "fn @a(f:fn()->u64)->u8{f()}", "return outside declared range", "range"),
        ("zero", "fn a(f:fn()->u64)->u64{1@/f()}", "possible division by zero", "range"),
        ("outer", "fn a(f:fn()->u64,x:u8)->u64{f()} fn n()->u64{1} fn b()->u64{a(n,@256)}",
         "argument outside declared range", "range"),
        ("receiver", "fn a(f:fn()->unit)->unit needs{stdout}{f()}fn n()->unit{}fn b()->unit{@a(n)}",
         "missing effect", "effect"),
        ("pending", "fn a(f:fn(u64,u64)->u64)->unit{while true{let x=f(1,if true{@break}else{0});}}",
         "loop control with pending operands", "check"),
        ("pending-ref", "fn id(x:u64)->u64{x}fn a()->unit{while true{let x=apply(id,if true{@continue}else{0});}}",
         "loop control with pending operands", "check"),
    ]:
        yield name, [APPLY, source, "fn main()->unit{}"], message, code


def lexical_bindings(tmp, compiler):
    # Split immediately before the use. The private x is visible there,
    # and its call back to g would close a cycle if the bare name were
    # resolved as a function instead of an in-scope binding.
    receiver = "fn apply(f:fn()->u64)->u64{f()} "
    mismatch = "callback type mismatch"
    cycle = "recursive call cycle"
    for param, body, message in [
        ("x", "apply(@x)", mismatch),
        ("n", "let x:u64=if true{let y=n;y}else{0};if true{apply(@x)}else{0}", mismatch),
        ("n", "borrow x=packed_slice(0,1);apply(@x)", mismatch),
        ("n", "for x in range(n){let v=apply(@x);};0", mismatch),
        ("n", "fold x in range(n) with v=if true{n}else{0}{apply(@x)}", mismatch),
        ("n", "fold i in range(n) with x=fold j in range(n) with y=0{y}{apply(@x)}", mismatch),
        ("n", "match ok(n){ok(x){apply(@x)}err(e){0}}", mismatch),
        ("n", "match E.A(n){E.A(x) if apply(@x)>0{1} _{0}}", mismatch),
        ("n", "match E.A(n){E.A(x) if if true{true}else{false}{apply(@x)} _{0}}", mismatch),
        # These uses precede the binding, follow its scope, or call x directly.
        ("n", "let x=if true{let y=n;apply(@x)}else{0};x", cycle),
        ("n", "if true{let x=n;};apply(@x)", cycle),
        ("n", "for x in range(apply(@x)){};0", cycle),
        ("n", "fold i in range(n) with x=match ok(n){ok(y){apply(@x)}err(e){0}}{x}", cycle),
        ("n", "fold i in range(n) with x=if true{0}else{apply(@x)}{x}", cycle),
        ("n", "fold i in range(n) with x=fold if in range(n) with match=0{apply(@x)}{x}", cycle),
        ("n", "match E.A(n){E.A(x) if x>0{x} _{apply(@x)}}", cycle),
        ("x", "@x()", cycle),
    ]:
        types = "enum E{A(u64),B(bool)} " if "E.A" in body else ""
        head, tail = body.split("@")
        a = types + receiver + f"fn g({param}:u64)->u64{{" + head
        b = tail + "} private fn x()->u64{g(1)} fn main()->unit{}"
        paths = sources(tmp, "shadow", [a, b])
        offset = 0 if message == mismatch else b.index("g(1)")
        combined = len(a.encode()) + 1 + offset
        expected = dict(code="check" if message == mismatch else "name", message=message,
                        file=str(paths[1]), byte=offset, combinedByte=combined, line=1, column=offset + 1)
        for flags in [("--json",), ("--json", "--all")]:
            issues = check(compiler, *paths, flags=flags)["diagnostics"]
            assert issues == [expected], (body, flags, issues)
        exe = tmp / "invalid"
        result = run([*compiler, "build", "--reachable", *paths, "-o", exe], 2)
        assert not exe.exists() and not result.stdout, result
        assert result.stderr == f"{message} {combined}\n".encode(), (body, result)

    # Each forward dependency is needed at runtime. Scalar parameters and
    # locals can share the spelling of a direct call or deferred handler.
    paths = sources(tmp, "forward-shadow", [
        """fn main()->unit needs{stdout}{print(g(0,0,0))}
        fn g(apply:u64,direct:u64,step:u64)->u64{
            let later=if true{let y=1;apply(""",
        """later)}else{0};
            if true{let after=0;};
            let n=fold i in range(1) with after=if true{apply(after)}else{0}{after};
            let start=1;
            let plan=and_then(defer(start,direct()),step);
            match run(plan,true){ok(v){wrap_add(v,wrap_add(later,n))}err(e){e}}
        }""" + receiver + """
        private fn later()->u64{19}
        private fn after()->u64{20}
        private fn direct()->u64{1}
        private fn start(n:u64,s:bool)->result{ok(n)}
        private fn step(n:u64,s:bool)->result{ok(wrap_add(n,2))}""",
    ])
    assert check(compiler, *paths, ok=True)["count"] == 8
    for flags in [(), ("--reachable",)]:
        exe = tmp / "live"
        run([*compiler, "build", *flags, *paths, "-o", exe])
        result = run([*compiler[:-1], exe])
        assert result.stdout == b"42\n" and not result.stderr, result
        exe.unlink()


def diagnostics(tmp, compiler):
    source = tmp / "check.oil"
    source.write_text("fn main()->unit{use_it(1)} fn use_it(n:u8,f:fn(u64,bool,bytes,slice)->unit)->unit{}")
    result = run([*compiler, "check", "--json", "--detail", source], 2)
    issue, = json.loads(result.stdout)["diagnostics"]
    assert issue["code"] == "call.missing" and issue["parameter"] == "f", issue
    assert issue["expectedType"] == "fn(u64,bool,bytes,slice)->unit", issue

    source.write_text("""fn main()->unit{let x=first();}
        fn first()->u64{apply(broken,1)}
        fn broken(x:u64)->u64{false}
        fn second()->u64{apply(noisy,1)}
        fn noisy(x:u64)->u64 needs{stdout}{x}
        fn third(f:fn(u64)->u64)->u64{f()}
        """ + APPLY)
    result = run([*compiler, "check", "--json", "--all", source], 2)
    issues = json.loads(result.stdout)["diagnostics"]
    assert [d["message"] for d in issues] == [
        "return type mismatch", "callback must be pure", "invalid callback arguments"
    ], issues


def verify(tmp):
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    for cpu, key in [("x64", "QEMU_X86_64"), ("arm64", "QEMU_AARCH64")]:
        if cpu != host and os.environ.get(key):
            runners[cpu] = [os.environ[key]]
    stages = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else tmp
    if stages == tmp:
        for cpu in TARGETS:
            run([BOOT / "seeds" / f"oil-linux-{host}", "build", BOOT / "oil.oil",
                 "-o", tmp / f"oil-linux-{cpu}", "--target", f"linux-{cpu}"])
    compilers = {cpu: [*runner, stages / f"oil-linux-{cpu}"] for cpu, runner in runners.items()}
    for compiler in compilers.values():
        diagnostics(tmp, compiler)
        lexical_bindings(tmp, compiler)
    for good, case in enumerate(programs(), 1):
        accept(tmp, compilers, runners, *case)
    for bad, case in enumerate(rejections(), 1):
        reject(tmp, compilers, case[0] + "-bad", *case[1:])
    print(f"Verified {good} callback programs, {bad} rejections, diagnostics and lexical bindings. "
          f"Built both Linux targets, ran {', '.join(runners)}.")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.py [STAGED_COMPILERS_DIRECTORY]")
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
