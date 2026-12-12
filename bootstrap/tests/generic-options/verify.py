"""Compare generic option fields with their concrete native record layouts."""
import argparse
from importlib import import_module
from itertools import product
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from errors import rejections
from generics.verify import hosts, sample

# Use the same bootstrap, strict checks and rejection tests as the two
# constituent features. The sibling directories have hyphenated names.
records = import_module("generic-records.verify")
fields = import_module("record-options.verify")


def matrix(generic):
    # Permute parameters independently of field order. All 81 instances
    # share the last available descriptor in the generic program.
    types = ("u64", "bool", "bytes")
    declarations = []
    if generic:
        declarations = [f"record Pad{i}(x:bool);" for i in range(255)]
        declarations.append("record Quad<B,D,A,C>(a:option<A>,b:option<B>,c:option<C>,d:option<D>);")
    functions = ["""
fn show_u64(x:option<u64>)->unit needs{stdout}{match x{some(n){print(n)}none{print("-")}}}
fn show_bool(x:option<bool>)->unit needs{stdout}{match x{some(b){print(if b{"yes"}else{"no"})}none{print("-")}}}
fn show_bytes(x:option<bytes>)->unit needs{stdout}{match x{some(s){print(s)}none{print("-")}}}
"""]
    calls, output = ["fn main()->unit needs{stdout}{"], []
    for row, kinds in enumerate(product(range(3), repeat=4)):
        names = [types[i] for i in kinds]
        values = [sample(kind, row, i) for i, kind in enumerate(kinds)]
        if generic:
            ctor = "Quad"
            ty = "Quad<" + ",".join(names[i] for i in (1, 3, 0, 2)) + ">"
        else:
            ctor = ty = f"Quad{row}"
            params = ",".join(f"{key}:option<{kind}>" for key, kind in zip("abcd", names))
            declarations.append(f"record {ctor}({params});")
        # Two arguments plus six copies use exactly 64 local words.
        copies = "".join(f"let x{i}=left;" for i in range(6))
        functions.append(f"fn merge{row}(left:{ty},right:{ty})->{ty}{{{copies}"
                         f"{ctor}(c:right.c,a:right.a,..x5)}}")
        args = ",".join(f"some({value})" for value, _ in values)
        calls.extend([
            f"if true {{let old={ctor}({args});",
            f"let empty:{ty}={ctor}(d:none,c:none,b:none,a:none);",
            f"let half=merge{row}(old,empty);",
            f"let other={ctor}(d:none,c:old.c,b:none,a:old.a,..half);",
        ])
        for var, present in (("old", "abcd"), ("empty", ""), ("half", "bd"), ("other", "ac")):
            for key, kind, (_, text) in zip("abcd", names, values):
                calls.append(f"show_{kind}({var}.{key});")
                output.append(text if key in present else "-")
        calls.append("};")
    return "\n".join(declarations + functions + calls + ["}"]), ("\n".join(output) + "\n").encode()


def fixtures(folder):
    good = {p: p.with_suffix(".out").read_bytes() for p in sorted((HERE / "pass").glob("*.oil"))}
    assert good and {p.with_suffix(".out") for p in good} == set((HERE / "pass").glob("*.out"))
    for generic, name in [(True, "generic"), (False, "concrete")]:
        program, expected = matrix(generic)
        path = folder / f"{name}.oil"
        path.write_text(program)
        good[path] = expected
    bad = {}
    for name, source, message, flags in rejections():
        path = folder / f"{name}.oil"
        assert path not in bad and source.count("@") <= 1
        path.write_text(source.replace("@", ""))
        at = source.encode().index(b"@") if "@" in source else None
        bad[path] = (message, flags, at)
    return good, bad


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stages", type=Path, nargs="?")
    parser.add_argument("--both", action="store_true", help="require both Linux compiler hosts")
    args = parser.parse_args()
    runners, targets = hosts()
    if set(targets) != set(fields.TARGETS) or (args.both and len(runners) != 2):
        parser.error("requires Linux x64 or ARM64 and the other CPU's emulator for --both")
    images = {}
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        compilers = args.stages.resolve() if args.stages else records.stage(folder)
        good, bad = fixtures(folder)
        for host, runner in runners.items():
            compiler = [*runner, compilers / f"oil-{host}"]
            for path, expected in good.items():
                fields.valid(compiler, runner, host, folder, path, expected, images)
            for target in targets:
                assert images[folder / "generic.oil", target] == images[folder / "concrete.oil", target], target
            for path, error in bad.items():
                fields.invalid(compiler, folder, path, *error)
            for case, expected, actual in [
                ("call", "Box<bool>", "Box<bytes>"),
                ("projected-call", "option<bytes>", "option<u64>"),
            ]:
                issue = fields.check(compiler, folder / f"{case}.oil", ("--detail",), error=True)
                assert issue["code"] == "call.type" and issue["expectedType"] == expected, issue
                assert issue["actualType"] == actual, issue
            print(f"{host} passed {len(good)} programs, 81 matching concrete layouts and "
                  f"{len(bad)} rejections for {', '.join(targets)}")
        if len(runners) == 2:
            print("Both Linux compilers produced identical images per target")


if __name__ == "__main__":
    main()
