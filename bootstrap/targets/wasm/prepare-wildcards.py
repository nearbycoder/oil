"""Collect native output and diagnostic locations for the Wasm wildcard tests."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from exclusive.verify import check
from generics.verify import build, cases
from wildcards.verify import HERE, widths


def prepare(folder, seed, host):
    folder.mkdir()
    accepted, rejected = cases(folder, HERE, widths)
    programs, diagnostics = [], []
    for source, expected in accepted.items():
        exe = folder / source.stem
        build([seed], source, exe, host)
        output = subprocess.check_output([exe], timeout=15)
        assert output == expected, source
        programs.append(dict(path=str(source), output=output.decode()))
    for source, message in rejected.items():
        issue, = check([seed], "--json", source, ok=False)["diagnostics"]
        assert issue["message"] == message, issue
        diagnostics.append(issue)
    return dict(programs=programs, diagnostics=diagnostics)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "wildcards", *sys.argv[2:]), sys.stdout)
