"""Check the portable interpolation examples and original native locations."""
from importlib import import_module
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tests"))
native = import_module("native-interpolation.verify")


def prepare(folder, compiler):
    folder.mkdir()
    programs = {}
    for path, expected in native.programs(folder):
        if path.stem not in {"messages", "tickets", "manifest", "slots", "arena", "scope"}:
            continue
        exe = folder / path.stem
        native.run([compiler, "build", "--checked", path, "-o", exe])
        assert native.run([exe]).stdout == expected, path
        programs[path.stem] = dict(path=str(path), output=expected.decode())

    rejected = []
    for i, (marked, message, code) in enumerate(native.failures()):
        if code == "discarded-result" or "borrow " in marked:
            continue
        path = folder / f"bad-{i}.oil"
        before, after = ("// é\r\n" + marked).encode().split(b"@")
        path.write_bytes(before + after)
        checked = native.run([compiler, *native.CHECK, path], 2)
        issue, = json.loads(checked.stdout)["diagnostics"]
        assert (issue["message"], issue["code"], issue["byte"]) == (message, code, len(before)), issue
        rejected.append(dict(path=str(path), message=message, offset=len(before)))
    return dict(programs=programs, rejected=rejected)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "interpolation", sys.argv[2]), sys.stdout)
