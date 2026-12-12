"""Exercise the loan-intervals byte oracle through two levels of helpers."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests" / "loan-intervals"))
from programs import HEADER, WORD, cases
from verify import check, execute, run


def program(batch):
    functions = []
    calls = []
    for case in batch:
        action, _ = case.action()
        call = f"relay_{case.op}({case.dest}, {case.count}, {case.index})"
        functions.append(case.function().replace(f"let n = {action};", f"let n = {call};"))
        calls.append(f"    {case.name}();\n")
    helpers = []
    for op, action in (
        ("packed_set", "packed_set(p, 33)"),
        ("packed_put_word", f"packed_put_word(p, {WORD})"),
        ("put_cell", f"put_cell(p, {WORD})"),
        ("packed_copy", "packed_copy(p, 64, n)"),
        ("packed_remove", "packed_remove(p, n, 256)"),
        ("packed_read", "value(packed_read(p, n))"),
        ("slice_put", "value(slice_put(packed_slice(p, n), i, 33))"),
    ):
        signature = "(p:u64, n:u64, i:u64) -> u64 needs { native, stdin }"
        helpers.append(f"fn relay_{op}{signature} {{ store_{op}(i, p, n) }}\n"
                       f"fn store_{op}(i:u64, p:u64, n:u64) -> u64 needs {{ native, stdin }} {{ {action} }}\n")
    return (HEADER + "".join(functions + helpers) + "fn main() -> unit needs { native, stdin, stdout } {\n"
            + "".join(calls) + "}\n")


def verify(tmp, runners):
    probes = list(cases())
    for start in range(0, len(probes), 128):
        batch = probes[start:start + 128]
        source = program(batch)
        path = tmp / f"helpers-{start}.oil"
        path.write_text(source, encoding="ascii")
        expected = [c for c in batch if c.overlap]
        reference = None
        for target, runner in runners:
            proc = run(*runner, tmp / target, path)
            assert proc.returncode == int(bool(expected)) and not proc.stderr, proc
            doc = json.loads(proc.stdout)
            assert reference is None or reference == doc, "helper diagnostics differ between targets"
            reference = doc
            assert doc["loans"] == len(batch) and doc["unknowns"] == 0
            assert doc["conflicts"] == doc["count"] == len(doc["diagnostics"]) == len(expected)
            for d, case in zip(doc["diagnostics"], expected):
                owner = source.index("fn " + case.name + "(") + 3
                assert d["owner"]["byte"] == owner and d["evidence"] == "packed-overlap", (case, d)
                assert d["byte"] == source.index("relay_" + case.op + "(", owner)
                assert d["borrow"]["byte"] == source.index("borrow v =", owner) + len("borrow ")
                site = d["effectSite"]
                assert source[site["byte"]:site["endByte"]] == case.op and d["argument"] is None
                assert source[slice(*d["destinationSpan"])] == ("packed_slice(p, n)" if case.op == "slice_put" else "p")
            image = tmp / f"helpers-{start}-{target}"
            compiler = [*runner, tmp / f"oil-{target}"]
            assert not check(compiler, path, flags=("--must-use",))
            build = run(*compiler, "build", "--must-use", path, "-o", image, "--target", target)
            assert build.returncode == 0 and not build.stderr and not build.stdout, build
            # Exhaust the generator so its trailing output and exit checks run.
            observed = dict(execute(runner, image, batch))
            assert {name for name, (verdict, _) in observed.items() if verdict == "gap"} == {c.name for c in expected}
    overlap = sum(c.overlap for c in probes)
    print(f"Helper calls matched {overlap} observed mutations and {len(probes) - overlap} stable controls per target")


folder, host, other, emulator = sys.argv[1:]
verify(Path(folder), [(host, [])] + ([(other, [emulator])] if emulator else []))
