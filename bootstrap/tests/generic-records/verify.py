"""Verify record type inference, identity and layout across compiler hosts."""
import itertools
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, hosts, sample, verify
from parametric.verify import display


def matrix(source):
    # Leave one nominal slot for all 256 instances plus abstract calls.
    # Permute both the formal names and the return arguments. Inferring the
    # same variable ID in caller and callee must still bind the callee.
    lines = [f"record Slot{i}(x:bool);" for i in range(255)] + [
        "record Row<A,B,C,D>(a:A,b:B,c:C,d:D);",
        "fn relay<A,B,C,D>(x:Row<A,B,C,D>)->Row<B,D,A,C>{rotate(x)}",
        "fn rotate<D,A,C,B>(x:Row<A,B,C,D>)->Row<B,D,A,C>{",
        "    Row(d:x.c,b:x.d,a:x.b,c:x.a)",
        "}",
        "fn main()->unit needs{stdout}{",
    ]
    types = ["u64", "bool", "bytes", "slice"]
    order = [1, 3, 0, 2]
    output = []
    for row, kinds in enumerate(itertools.product(range(4), repeat=4)):
        values = [sample(kind, row, i) for i, kind in enumerate(kinds)]
        args = ",".join(expr for expr, _ in values)
        result = ",".join(types[kinds[i]] for i in order)
        lines.append(f"if true {{let x:Row<{result}>=relay(Row({args}));")
        lines.append("let y=Row(d:x.d,..x);")
        for field, i in zip("abcd", order):
            lines.append(f"print({display(kinds[i], 'y.' + field)});")
            output.append(values[i][1])
        lines.append("};")
    source.write_text("\n".join(lines + ["}"]))
    return ("\n".join(output) + "\n").encode()


def details(compiler, source):
    # Both inferred and still-unbound formals should be legible in JSON.
    header = """record Duo<A,B>(a:A,b:B);
        fn take<Key,Value>(key:Key,p:Duo<Key,Value>)->unit{}
        fn main()->unit{"""
    for call, expected, actual in [
        ("take(1,Duo(false,2))", "Duo<u64,Value>", "Duo<bool,u64>"),
        ('take("key")', "Duo<bytes,Value>", None),
    ]:
        source.write_text(header + call + "}")
        p = subprocess.run([*compiler, "check", "--json", "--detail", source],
                           capture_output=True, timeout=15)
        assert p.returncode == 2 and not p.stderr, p
        issue, = json.loads(p.stdout)["diagnostics"]
        assert issue["expectedType"] == expected and issue.get("actualType") == actual, issue
        assert issue["argumentIndex"] == 1 and issue["parameter"] == "p", issue


def layout(compiler, tmp, host, target):
    # A shared generic body and an equivalent concrete record should agree
    # down to the instruction bytes, including argument and return layout.
    source = tmp / "layout.oil"
    for kind, args in [("u64", "1,18446744073709551615"), ("bool", "false,true")]:
        program = """record Pair<T>(a:T,b:T);
            fn copy<T>(p:Pair<T>)->Pair<T>{Pair(a:p.b,..p)}
            fn main()->unit{let x=copy(Pair(ARGS)).a;}""".replace("ARGS", args)
        source.write_text(program)
        generic = tmp / f"generic-{host}-{target}-{kind}"
        build(compiler, source, generic, target)
        source.write_text(program.replace("<T>", "").replace(":T", ":" + kind))
        concrete = tmp / f"plain-{host}-{target}-{kind}"
        build(compiler, source, concrete, target)
        assert generic.read_bytes() == concrete.read_bytes(), (host, target, kind)
    if host == target:
        details(compiler, source)


def stage(tmp):
    boot = HERE.parents[1]
    runners, targets = hosts()
    native = next(cpu for cpu, runner in runners.items() if not runner)
    seed = boot / "seeds" / f"oil-{native}"
    for target in targets:
        build([seed], boot / "oil.oil", tmp / f"oil-{target}", target)
    for host, runner in runners.items():
        for target in targets:
            rebuilt = tmp / f"rebuilt-{host}-{target}"
            build([*runner, tmp / f"oil-{host}"], boot / "oil.oil", rebuilt, target)
            assert rebuilt.read_bytes() == (tmp / f"oil-{target}").read_bytes(), (host, target)
    return tmp


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [STAGED_COMPILERS_DIRECTORY]")
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        compilers = Path(sys.argv[1]) if len(sys.argv) == 2 else stage(tmp)
        verify(tmp, compilers, HERE, matrix, layout,
               " including 256 substitutions, layout and detailed diagnostics")
