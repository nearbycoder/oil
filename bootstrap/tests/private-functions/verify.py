"""Check file-local function lookup in the native compiler."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from forward.verify import run
from multi.verify import check, compilers


def source(folder, name, body):
    path = folder / f"{name}.oil"
    path.write_text(body)
    return path


def accepted(compiler, folder):
    main, left, right = (HERE / f"{name}.oil" for name in ("main", "left", "right"))
    # Reverse declaration order without imports, so both shared functions
    # and private callbacks must resolve through forward references.
    explicit = []
    for path in (main, right):
        lines = path.read_text().splitlines(keepends=True)
        body = "".join(line for line in lines if not line.startswith("use "))
        explicit.append(source(folder, path.stem, body))
    for paths in [(main,), (right, main, left), (*explicit, left)]:
        report = check(compiler, *paths, flags=("--json",), ok=True)
        collected = check(compiler, *paths, ok=True)
        assert report["count"] == 9 and collected == report, (report, collected)
        for flags in [(), ("--reachable",)]:
            exe = folder / "app"
            run([*compiler, "build", *flags, *paths, "-o", exe])
            p = run([*compiler[:-1], exe])
            assert p.stdout == b"22\n42\n" and not p.stderr, p
            exe.unlink()


def reject(compiler, *paths, command="build"):
    issue, = check(compiler, *paths, flags=("--json",))["diagnostics"]
    rows = check(compiler, *paths)["diagnostics"]
    assert rows == [issue], (rows, issue)
    exe = paths[0].parent / "invalid"
    p = run([*compiler, command, *paths, "-o", exe], status=2)
    assert p.stderr and not p.stdout and not exe.exists(), p
    return issue


def visibility(compiler, folder):
    helpers = """fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}
private fn hidden(x:u64)->u64{x}
private fn step(x:u64,s:bool)->result{ok(x)}"""
    for expr in ("hidden(4)", "apply(hidden,4)", "defer(step,4)"):
        body = "fn main()->unit{let x=" + expr + ";}"
        owner = source(folder, "owner", helpers)
        caller = source(folder, "caller", "use owner;\n" + body)
        issue = reject(compiler, caller)
        assert issue["file"] == str(caller), issue
        caller.write_text(body)
        for paths in [(owner, caller), (caller, owner)]:
            issue = reject(compiler, *paths)
            assert issue["file"] == str(caller), issue
            name = "hidden" if "hidden" in expr else "step"
            assert issue["code"] == "name" and issue["byte"] == body.index(name), issue
        # The same call or handler is valid with an unmarked declaration.
        owner.write_text(helpers.replace("private ", ""))
        check(compiler, caller, owner, ok=True)


def split_calls(compiler, folder):
    # The handler's closing delimiter and a callback argument can both
    # belong to a different file than the unresolved callee.
    for head, tail, name in [
        ("defer(step", ",4)", "step"),
        ("and_then(defer(base,4),step", ")", "step"),
        ("recover(defer(base,4),step", ")", "step"),
        ("apply(", "plus,2)", "apply"),
        ("optional(", "none)", "optional"),
    ]:
        text = "fn main()->unit{let x=" + head
        caller = source(folder, "head", text)
        rest = tail + ";}" + """
fn base(x:u64,s:bool)->result{ok(x)}
private fn step(x:u64,s:bool)->result{ok(x)}
private fn plus(x:u64)->u64{x}
private fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}
private fn optional(x:option<u64>)->u64{0}
"""
        owner = source(folder, "owner", rest)
        issue = reject(compiler, caller, owner)
        assert (issue["file"], issue["byte"], issue["code"]) == (
            str(caller), text.index(name), "name"), issue
        detailed, = check(compiler, caller, owner, flags=("--json", "--detail"))["diagnostics"]
        assert detailed == issue, detailed
        owner.write_text(rest.replace("private fn " + name, "fn " + name))
        check(compiler, caller, owner, ok=True)


def declarations(compiler, folder):
    entry = source(folder, "entry", "fn main()->unit{}")
    helper = "private fn f()->unit{}"
    first = source(folder, "first", helper)
    for prefix in ("", "export "):
        shared = source(folder, "shared", prefix + "fn f()->unit{}")
        reject(compiler, shared, first, entry)
        reject(compiler, first, shared, entry)
    reject(compiler, source(folder, "duplicate", helper + helper), entry)
    reject(compiler, source(folder, "main", "private fn main()->unit{}"))

    # One explicit fragment may finish a shared function. No part of a
    # private declaration, including the modifier, can cross this boundary.
    for head, tail in [("private", "fn f()->unit{}"), ("private fn", "f()->unit{}"),
                       ("private fn f()->unit needs{stdout}", "{print(1)}"),
                       ("private fn f()->unit{", "}")]:
        a = source(folder, "head", head)
        b = source(folder, "tail", tail)
        reject(compiler, a, b, entry)
        a.write_text(head[len("private"):])
        check(compiler, a, b, entry, ok=True)

    # Exercise the last two file slots with distinct private declarations.
    blank = source(folder, "blank", "")
    second = source(folder, "second", helper)
    check(compiler, entry, *([blank] * 2045), first, second, ok=True)
    check(compiler, entry, *([blank] * 2047), first)


def diagnostics(compiler, folder):
    # A failed helper suppresses its own caller only. Another file has
    # a working helper of the same name, and main has no visible helper.
    broken = source(folder, "broken", "fn first()->u64{hidden()}\nprivate fn hidden()->u64{invalid}")
    other = source(folder, "other", "fn second()->u64{let n=hidden();elsewhere}\nprivate fn hidden()->u64{3}")
    entry = source(folder, "entry", "use broken; use other;\nfn main()->unit{let x=hidden();}")
    for paths in [(entry,), (entry, other, broken)]:
        order = paths if len(paths) > 1 else (entry, broken, other)
        rows = check(compiler, *paths)["diagnostics"]
        expected = []
        for path, marker in [(broken, "invalid"), (other, "elsewhere"), (entry, "hidden")]:
            offset = path.read_bytes().index(marker.encode())
            base = sum(p.stat().st_size + 1 for p in order[:order.index(path)])
            expected.append((str(path), offset, base + offset))
        assert [(r["file"], r["byte"], r["combinedByte"]) for r in rows] == expected, rows


def model(compiler, folder):
    # Calls in the generated driver must use the model's file for lookup.
    source(folder, "foreign", "private fn valid(s:u64)->bool{false}")
    helpers = """use foreign;
private fn next(s:u64,a:u64,i:u64,t:u64)->u64{s}
private fn visible(s:u64)->u64{s}
"""
    declaration = """model Demo {
    initial 0; actions 1; actors 1;
    step next; reference next; observe visible; invariant valid;
}"""
    entry = source(folder, "simulation", helpers + declaration)
    issue = reject(compiler, entry, command="model")
    assert issue["file"] == str(entry) and issue["byte"] == entry.read_bytes().index(b"valid"), issue
    program = helpers + "private fn valid(s:u64)->bool{true}\n" + declaration
    for name in ("next", "let", "x" * 40000):
        entry.write_text(program.replace("next", name))
        run_model(compiler, entry, folder)
    zeros = "0" * 40000
    entry.write_text(program.replace("initial 0", "initial " + zeros + "18446744073709551615")
                     .replace("actors 1", "actors " + zeros + "1"))
    run_model(compiler, entry, folder)
    entry.write_text(entry.read_text().replace("51615", "51616"))
    assert reject(compiler, entry, command="model")["message"] == "integer overflow"


def run_model(compiler, entry, folder):
    check(compiler, entry, ok=True)
    exe = folder / "simulation"
    run([*compiler, "model", entry, "-o", exe])
    p = run([*compiler[:-1], exe, "--seed", "42", "--runs", "1", "--steps", "2"])
    result = json.loads(p.stdout)
    assert result["ok"] and result["checkedSteps"] == 2, p
    exe.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seeds", nargs="?", type=Path, default=HERE.parents[1] / "seeds")
    for host, compiler in compilers(parser.parse_args().seeds.resolve()):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            accepted(compiler, folder)
            visibility(compiler, folder)
            split_calls(compiler, folder)
            declarations(compiler, folder)
            diagnostics(compiler, folder)
            model(compiler, folder)
        print(f"{host} verified private functions, cross-file visibility and diagnostic order")


if __name__ == "__main__":
    main()
