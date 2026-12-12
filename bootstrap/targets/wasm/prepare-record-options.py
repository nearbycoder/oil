"""Run the native record layout generator and collect shared Wasm cases."""
import json
from pathlib import Path
import runpy
import sys

TESTS = Path(__file__).resolve().parents[2] / "tests"
native = runpy.run_path(str(TESTS / "record-options/verify.py"))


def prepare(folder, seed):
    folder.mkdir()
    good, bad = native["fixtures"](folder, True)
    # Generic functions and borrow statements are outside the Wasm grammar.
    del good[TESTS / "record-options/pass/aliases.oil"]
    del good[folder / "fields-replacement-8.oil"]
    for name in ("record-options", "record-option-limits"):
        good[TESTS / "portable" / (name + ".oil")] = None
    programs, diagnostics = [], []
    for path, expected in good.items():
        exe = folder / path.stem
        native["run"]([seed, "build", path, "-o", exe])
        output = native["run"]([exe]).stdout
        assert expected is None or output == expected, path
        programs.append(dict(path=str(path), output=output.decode()))

    for path, (message, flags, _) in bad.items():
        if flags:
            continue
        issue = native["check"]([seed], path, (), error=True)
        assert message in issue["message"], (path, issue)
        diagnostics.append(dict(path=str(path), message=message))
    return dict(programs=programs, diagnostics=diagnostics)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "record-options", sys.argv[2]), sys.stdout)
