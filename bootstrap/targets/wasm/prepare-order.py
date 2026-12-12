"""Run the strict unsigned subtraction fixtures with the rebuilt native compiler."""
import json
from pathlib import Path
import runpy
import subprocess
import sys

TESTS = Path(__file__).resolve().parents[2] / "tests"
sys.path.insert(0, str(TESTS))
from exclusive.verify import check
from generics.verify import build

native = runpy.run_path(str(TESTS / "order-ranges/verify.py"))

# Wasm already accepts a subtraction on a guarded accumulator and in
# an unreachable arm with disjoint ranges. Exercise each with real inputs.
WASM_ONLY = {
    ("a:u64,b:u64", "fold i in range(3) with n=b { if n>a { n@-a } else { 0 } }"): ("2,9", 3),
    ("a:u8[4..=6],b:u8[0..=3]", "if b>a { b@-a } else { 0 }"): ("4,3", 0),
}


def prepare(folder, compiler, host):
    folder.mkdir()
    matrix = folder / "matrix.oil"
    strict = TESTS / "order-ranges/strict.oil"
    programs, rejected = [], []
    cases = [(matrix, native["matrix"](matrix)), (strict, strict.with_suffix(".out").read_bytes())]
    for path, expected in cases:
        exe = folder / path.stem
        build([compiler], path, exe, host)
        output = subprocess.check_output([exe], timeout=15)
        assert output == expected, path
        programs.append(dict(path=str(path), output=output.decode()))

    for i, (params, body, message) in enumerate(native["failures"]()):
        function = f"fn bad({params})->u64 {{ {body} }}"
        marked = function + " fn main()->unit {}"
        path = folder / f"bad-{i}.oil"
        path.write_text(marked.replace("@", ""))
        issue, = check([compiler], "--json", path, ok=False)["diagnostics"]
        assert (issue["message"], issue["byte"]) == (message, marked.index("@")), issue
        if (params, body) in WASM_ONLY:
            args, value = WASM_ONLY[params, body]
            run = folder / f"wasm-{i}.oil"
            run.write_text(function.replace("@", "") + f" fn main()->unit needs{{stdout}}{{print(bad({args}))}}")
            programs.append(dict(path=str(run), output=f"{value}\n"))
            continue
        if "if a>a" in body:
            # A self-comparison gives Wasm no order proof at all.
            marked = marked.replace("@/(a-a)", "/(a@-a)")
            message = "possible underflow"
        if message == "possible underflow":
            message = "possible subtraction underflow"
        rejected.append(dict(marked=marked, message=message))
    return dict(programs=programs, rejected=rejected)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "order", *sys.argv[2:]), sys.stdout)
