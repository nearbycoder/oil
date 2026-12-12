"""Exercise native scalar options and their two-word calling convention."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, hosts, verify


def slots(source):
    # All 16 arguments plus a local copy of each occupy exactly 64 slots.
    # Alternate the tags and arm order independently, then reverse every tag.
    params, copies, args, arms = [], [], [], []
    calls, output = [[], []], [[], []]
    for i in range(16):
        kind, value, display, expected = [
            ("u64", str(2**64 - 1 - i), "x", str(2**64 - 1 - i)),
            ("bool", "false", 'if x { "yes" } else { "no" }', "no"),
            ("bytes", f'"item{i}"', "x", f"item{i}"),
        ][i % 3]
        params.append(f"a{i}: option<{kind}>")
        copies.append(f"let b{i} = a{i};")
        args.append(f"b{i}")
        patterns = [f"some(x) {{ print({display}) }}", 'none { print("-") }']
        if i % 4 < 2:
            patterns.reverse()
        arms.append(f"match a{i} {{ {' '.join(patterns)} }};")
        for row in range(2):
            present = i % 2 == row
            calls[row].append(f"some({value})" if present else "none")
            output[row].append(expected if present else "-")
    signature = ", ".join(params)
    source.write_text("\n".join([
        f"fn show({signature}) -> unit needs {{ stdout }} {{", *arms, "}",
        f"fn copy({signature}) -> unit needs {{ stdout }} {{", *copies,
        f"show({', '.join(args)})", "}",
        "fn main() -> unit needs { stdout } {",
        *(f"copy({', '.join(call)});" for call in calls), "}",
    ]))
    return ("\n".join(output[0] + output[1]) + "\n").encode()


def compare_tags(compiler, tmp, host, target):
    # Compare constructors, forwarding, parameter slots and local storage.
    # The equivalent result uses an explicit zero in the absent payload.
    source = tmp / "tags.oil"
    for kind, value in [("u64", "18446744073709551615"), ("bool", "false"), ("bytes", '"x"')]:
        program = (
            f"fn make(x:{kind}, flag:bool)->option<{kind}>{{if flag {{some(x)}} else {{none}}}}"
            f"fn relay(x:option<{kind}>)->option<{kind}>{{x}}"
            f"fn main()->unit{{let a=relay(make({value},true));let b=relay(make({value},false));}}"
        )
        equivalent = (program.replace(f"option<{kind}>", f"result<{kind},u64>")
                      .replace("some(x)", "ok(x)").replace("none", "err(0)"))
        images = []
        for i, text in enumerate([program, equivalent]):
            source.write_text(text)
            dest = tmp / f"tag-{host}-{target}-{kind}-{i}"
            build(compiler, source, dest, target)
            images.append(dest.read_bytes())
        assert images[0] == images[1], (host, target, kind)


def compare_native_tags(compiler, tmp, host, target):
    compare_tags(compiler, tmp, host, target)
    source = tmp / "wrap.oil"
    for kind, value in [("u64", "18446744073709551615"), ("bool", "false"), ("bytes", '"x"')]:
        # A one-field record already has the same two words, in the same
        # order, as its standalone option. Projection needs no shuffle.
        images = []
        for i, (ret, value_expr) in enumerate([("Wrap", "w"), (f"option<{kind}>", "w.item")]):
            source.write_text(
                f"record Wrap(item:option<{kind}>);"
                f"fn get(w:Wrap)->{ret}{{{value_expr}}}"
                f"fn main()->unit{{let a=get(Wrap(some({value})));let b=get(Wrap(none));}}"
            )
            dest = tmp / f"wrap-{host}-{target}-{kind}-{i}"
            build(compiler, source, dest, target)
            images.append(dest.read_bytes())
        assert images[0] == images[1], (host, target, kind)


def diagnostics(compiler, tmp):
    for name, expected, actual in [
        ("call", "option<bytes>", "option<bool>"),
        ("from-result", "option<u64>", "result"),
        ("to-result", "result<u64,bool>", "option<u64>"),
        ("scalar", "u64", "option<u64>"),
    ]:
        source = HERE / "fail" / f"{name}.oil"
        p = subprocess.run([*compiler, "check", "--json", "--detail", source],
                           capture_output=True, timeout=15)
        assert p.returncode == 2 and not p.stderr, p
        issue, = json.loads(p.stdout)["diagnostics"]
        assert issue["code"] == "call.type" and issue["expectedType"] == expected, issue
        assert issue["actualType"] == actual, issue

    # A failed constructor abandons just its own body in collection mode.
    source = tmp / "errors.oil"
    source.write_text("""\
fn missing() -> unit { let x = none; }
fn nested() -> unit { let x = some(some(true)); }
fn from_result(x: result) -> option<u64> { x }
fn to_result(x: option<u64>) -> result { x }
fn main() -> unit { let x: option<bool> = 0; }
""")
    p = subprocess.run([*compiler, "check", "--json", "--all", source],
                       capture_output=True, timeout=15)
    assert p.returncode == 2 and not p.stderr, p
    issues = json.loads(p.stdout)["diagnostics"]
    assert [(issue["line"], issue["message"]) for issue in issues] == [
        (1, "cannot infer option payload"), (2, "invalid option payload type"),
        (3, "return type mismatch"), (4, "return type mismatch"), (5, "binding type mismatch"),
    ], issues


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [COMPILERS_DIRECTORY]")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        runners, _ = hosts()
        if len(sys.argv) == 2:
            compilers = Path(sys.argv[1])
        else:
            compilers = tmp
            root = HERE.parents[1]
            native = next(cpu for cpu, runner in runners.items() if not runner)
            seed = root / "seeds" / f"oil-{native}"
            for target in runners:
                build([seed], root / "oil.oil", tmp / f"oil-{target}", target)
        verify(tmp, compilers, HERE, slots, compare_native_tags)
        for host, runner in runners.items():
            diagnostics([*runner, compilers / f"oil-{host}"], tmp)
            print(f"{host} verified option diagnostics and matching result layouts")
