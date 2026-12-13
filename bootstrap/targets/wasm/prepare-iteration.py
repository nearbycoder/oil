"""Run the shared collection fixtures and record native rejection locations."""
from importlib import import_module
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tests"))
native = import_module("native-iteration.verify")


def prepare(folder, compiler):
    folder.mkdir()
    matrix = folder / "matrix.oil"
    source, expected = native.matrix()
    matrix.write_text(source)
    visits = native.HERE / "visits.oil"
    packet = b"samples\n0=194\n1=181\n2=1\n3=42\n4=0\n5=0\n6=1\n7=0\n8=1\n9=255\n"
    programs = []
    for path, output in [(matrix, expected), (visits, visits.with_suffix(".out").read_bytes()),
                         (HERE / "iteration.oil", packet)]:
        exe = folder / path.stem
        native.run([compiler, "build", "--checked", path, "-o", exe])
        assert native.run([exe]).stdout == output, path
        programs.append(dict(path=str(path), output=output.decode()))

    rejected = []
    for i, (marked, message, code) in enumerate(native.invalid()):
        path = folder / f"bad-{i}.oil"
        before, after = ("// π\r\n" + marked).encode().split(b"@")
        path.write_bytes(before + after)
        check = native.run([compiler, *native.CHECK, path], 2)
        issue, = json.loads(check.stdout)["diagnostics"]
        assert (issue["message"], issue["code"], issue["byte"]) == (message, code, len(before)), issue
        rejected.append(dict(path=str(path), message=message, code=code, offset=len(before)))
    return dict(programs=programs, rejected=rejected)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "iteration", sys.argv[2]), sys.stdout)
