"""Check field resolution, evaluation order and layout on the self-hosted compilers."""
import itertools
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, check, main


def permutations(source):
    # Prefixes and equal-length names must match exactly, even when all
    # arguments have the same type and any permutation would type-check.
    names = ["time", "time1", "time10", "time2", "times"]
    records, functions, calls, output = [], [], [], []
    for width in range(1, len(names) + 1):
        fields = names[:width]
        declaration = ", ".join(f"{name}: u64" for name in fields)
        body = " ".join(f"print(r.{name});" for name in fields)
        records.append(f"record Row{width}({declaration});")
        functions.append(f"fn show{width}(r: Row{width}) -> unit needs {{ stdout }} {{ {body} }}")
        for order in itertools.permutations(fields):
            args = ", ".join(f"{name}: {i}" for i, name in enumerate(order))
            calls.append(f"show{width}(Row{width}({args}));")
            output.extend(str(order.index(name)) for name in fields)
    source.write_text("\n".join([
        *records, *functions, "fn main() -> unit needs { stdout } {", *calls, "}",
    ]))
    return ("\n".join(output) + "\n").encode()


def telemetry(compiler, tmp, host, target):
    # Reproduce the agent review mutation in a private copy of the example.
    example = HERE.parents[1] / "examples/telemetry"
    source = tmp / "main.oil"
    source.write_bytes((example / "main.oil").read_bytes())
    events = (example / "events.oil").read_text()
    fields = "record Sample(time: u64, elapsed: u64,"
    assert events.count(fields) == 1, "update the telemetry declaration swap"
    swapped = events.replace(fields, "record Sample(elapsed: u64, time: u64,")
    for name, code in [("original", events), ("swapped", swapped)]:
        (tmp / "events.oil").write_text(code)
        exe = tmp / f"{name}-{host}-{target}"
        check(compiler, source)
        build(compiler, source, exe, target)
        if host == target:
            p = subprocess.run([*compiler[:-1], exe], input=b"R,100,14,1\nH,101\n",
                               capture_output=True, timeout=15)
            assert p.returncode == 0 and p.stdout == b"101,1,0,14,14\n" and not p.stderr, (name, p)


def verify_layout(compiler, tmp, host, target):
    # Labels in declaration order should leave no trace in the image.
    source = tmp / "layout.oil"
    program = """record Item(id: u64, valid: bool, size: u64[1..=8]);
        fn main() -> unit needs { stdout } {
            let item = Item(ARGS);
            if item.valid { print(item.id / item.size) }
        }"""
    plain = tmp / f"plain-{host}-{target}"
    labeled = tmp / f"labeled-{host}-{target}"
    source.write_text(program.replace("ARGS", "64, true, 8"))
    build(compiler, source, plain, target)
    source.write_text(program.replace("ARGS", "id: 64, valid: true, size: 8"))
    build(compiler, source, labeled, target)
    assert plain.read_bytes() == labeled.read_bytes(), (host, target)
    telemetry(compiler, tmp, host, target)


if __name__ == "__main__":
    main(HERE, permutations, verify_layout, " plus image equality and the telemetry declaration swap")
