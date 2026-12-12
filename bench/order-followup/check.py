"""Compare Linux x64 compilers with python3 -B -m bench.order-followup.check BEFORE AFTER."""

import argparse
import json
import tempfile
from pathlib import Path

from bootstrap.tests.forward.verify import TARGETS, check, run
from bootstrap.tests.limits import TOKENS


def cases(builtins):
    # Force indexing first. Check both bytes of fn and the cursor on fallback.
    caller = "fn main()->unit{later()} fn later()->unit{} "
    for i, tail in enumerate(("fx extra()->unit{}", "gn extra()->unit{}", "export")):
        yield f"keyword-{i}", caller + tail, "fn"
    for i, tail in enumerate(("fn", "fn 3()->unit{}", "export fn 3()->unit{}")):
        yield f"name-{i}", caller + tail, "expected identifier"

    # Descend into another chain with the outer plan still on the stack.
    # The final argument to recover0 is a local, even inside an active chain.
    for depth in (62, 63, 64, 126, 127, 128):
        plan = "and_then(defer(start,recover0(1,main)),next)"
        grouped = "(" * depth + plan + ")" * depth
        yield f"depth-{depth}", """
            fn main()->unit{let main=1;let p=recover(PLAN,finish);let r=run(p,true);}
            fn start(n:u64,b:bool)->result{let p=and_then(defer(finish,n),next);run(p,b)}
            fn next(n:u64,b:bool)->result{ok(n&255)}
            fn finish(n:u64,b:bool)->result{ok(n&255)}
            fn recover0(a:u64,b:u64)->u64{wrap_add(a,b)}
        """.replace("PLAN", grouped), None

    # An unmatched ')' in a child consumes the caller's defer bit. Treating
    # each body separately would incorrectly report a recursive call to main.
    yield "stray-close", """
        fn main()->unit{let p=and_then(defer(start,0),main);}
        fn start(n:u64,b:bool)->result{)ok(0)}
    """, "expected expression"

    model = """
        fn main()->unit{let n=inc(0);}
        fn inc(n:u64)->u64{wrap_add(n,1)}
        fn step(n:u64,a:u64,i:u64,t:u64)->u64{inc(n)}
        fn valid(n:u64)->bool{true}
        model Test{initial 0; actions 1; actors 1; step step; reference step; invariant valid;}
    """
    yield "model", model, None
    yield "after-model", model + "fn main()->unit{}", "model must be the last declaration"

    # Fill the token budget before detecting a cycle. The fixed text
    # takes 24 tokens plus EOF. One more opening parenthesis fails in lex.
    prefix = "fn main()->unit{later()}fn later()->unit{and_then("
    full = prefix + "(" * (TOKENS - builtins - 25) + "main()}"
    yield "full", full, "recursive call cycle"
    yield "overflow", full.replace("and_then(", "and_then(("), "too many tokens"


def compile_case(compiler, source, error):
    status = 2 if error else 0
    report = run([compiler, "check", "--json", source], status)
    assert not report.stderr
    messages = [d["message"] for d in json.loads(report.stdout)["diagnostics"]]
    assert messages == ([error] if error else []), (source, messages)
    outputs = [report.stdout]
    for cpu in TARGETS:
        image = source.with_suffix("." + cpu)
        result = run([compiler, "build", source, "-o", image, "--target", "linux-" + cpu], status)
        assert not result.stdout and image.exists() == (error is None), result
        outputs.append(result.stderr)
        if image.exists():
            outputs.append(image.read_bytes())
            image.unlink()
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        probe = Path(tmp) / "probe.oil"
        probe.write_text("fn main()->unit{}")
        info = check([args.before.resolve()], [probe], True)
        builtins = info["tokenSlots"] - info["tokens"] - 1  # exclude EOF
        for name, text, error in cases(builtins):
            source = Path(tmp) / (name + ".oil")
            source.write_text(text)
            expected = compile_case(args.before.resolve(), source, error)
            actual = compile_case(args.after.resolve(), source, error)
            assert actual == expected, name
    print("Matched forward-order diagnostics and images for both Linux targets")


if __name__ == "__main__":
    main()
