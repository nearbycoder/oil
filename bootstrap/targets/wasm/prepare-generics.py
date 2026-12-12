"""Collect native diagnostics and exercise the same concrete substitutions in Wasm."""
from importlib import import_module
from itertools import product
import json
from pathlib import Path
import sys

TESTS = Path(__file__).resolve().parents[2] / "tests"
sys.path.insert(0, str(TESTS))
from generics.verify import cases, sample
from parametric.verify import display

options = import_module("generic-options.verify")
native = options.fields


def matrix(optional):
    # Use the native sample values with a single declaration in the final
    # slot. Both matrices fit standalone, without generic helper functions.
    kinds = ("u64", "bool", "bytes", "slice")
    lines = [f"record Pad{i}(x:bool);" for i in range(255)]
    fields = ",".join(f"{c}:option<{c.upper()}>" if optional else f"{c}:{c.upper()}" for c in "abcd")
    lines.extend([f"record Row<B,D,A,C>({fields});", "fn main()->unit needs{stdout}{"])
    output = []
    for row, keys in enumerate(product(range(3 if optional else 4), repeat=4)):
        values = [sample(kind, row, i) for i, kind in enumerate(keys)]
        types = ",".join(kinds[keys[i]] for i in (1, 3, 0, 2))
        args = ",".join(f"some({v})" if optional else v for v, _ in values)
        lines.append(f"if true{{let x=Row({args});")
        if optional:
            lines.append(f"let z:Row<{types}>=Row(none,none,none,none);")
            lines.append("let y=Row(c:x.c,a:x.a,..z);")
        else:
            lines.append(f"let y:Row<{types}>=Row(d:x.d,..x);")
        for field, kind, (_, text) in zip("abcd", keys, values):
            if optional:
                lines.append(f'match y.{field}{{some(v){{print({display(kind, "v")})}}none{{print("-")}}}};')
                output.append(text if field in "ac" else "-")
            else:
                lines.append(f"print({display(kind, 'y.' + field)});")
                output.append(text)
        lines.append("};")
    source = "\n".join([*lines, "}"])
    assert len(source.encode()) <= 65536
    return source, ("\n".join(output) + "\n").encode()


def prepare(folder, compiler):
    folder.mkdir()
    good, bad = options.fixtures(folder)
    _, records = cases(folder, options.records.HERE, None)
    for path, message in records.items():
        bad[path] = message, (), None

    # The native updates fixture uses a generic helper. Check the accepted
    # concrete programs directly, including the original 64-slot matrix.
    del good[options.HERE / "pass/updates.oil"]
    for name, optional in [("scalars", False), ("options", True)]:
        source, expected = matrix(optional)
        path = folder / (name + ".oil")
        path.write_text(source)
        good[path] = expected

    programs = {}
    for path, expected in good.items():
        exe = folder / path.stem
        native.run([compiler, "build", *native.FLAGS, path, "-o", exe])
        assert native.run([exe]).stdout == expected, path
        programs[path.stem] = dict(path=str(path), output=expected.decode())

    failures = []
    for path, (message, flags, at) in bad.items():
        issue = native.check([compiler], path, flags, error=True)
        assert message in issue["message"] and (at is None or at == issue["byte"]), (path, issue)
        failures.append(dict(path=str(path), message=message, offset=issue["byte"]))
    return dict(programs=programs, failures=failures)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "generics", sys.argv[2]), sys.stdout)
