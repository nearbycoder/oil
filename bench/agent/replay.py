"""Replay the saved drafts. This checks their behavior, not future model success."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SEED = HERE.parents[1] / "bootstrap/seeds/oil-linux-x64"
EXPECTED = {
    "mean": [(b"", b"6\nempty\n")],
    "digit": [(b"", b"7\ninvalid\n")],
    "binary": [(b"\x00ab", b"3\n0\n"), (b"", b"empty\n"), (b"\xff123456789", b"8\n255\n")],
    "modules": [(b"", b"4\n7\ndone\n")],
}


def replay(command, work):
    examples = json.loads((HERE / "drafts.json").read_text())
    for name, case in examples["tasks"].items():
        for key in ("before", "repair", "after"):
            if key not in case:
                continue
            directory = work / f"{name}-{key}"
            directory.mkdir()
            for filename, text in case[key].items():
                if filename not in ("main.oil", "events.oil"):
                    raise ValueError(filename)
                (directory / filename).write_text(text)
            result = subprocess.run([*command, "check", "--json", "main.oil"], cwd=directory,
                                    capture_output=True, timeout=5)
            report = json.loads(result.stdout)
            expected = case.get("error") if key == "before" else None
            if expected:
                if (result.returncode != 2 or report["ok"] or
                        report["diagnostics"][0]["message"] != expected):
                    raise ValueError((name, key, report))
            else:
                if result.returncode or not report["ok"]:
                    raise ValueError((name, key, report))
                subprocess.run([*command, "build", "main.oil", "-o", "app"], cwd=directory,
                               check=True, timeout=5)
                for data, output in EXPECTED[name]:
                    run = subprocess.run([*command[:-1], "./app"], input=data, cwd=directory,
                                         check=True, capture_output=True, timeout=5)
                    if run.stdout != output or run.stderr:
                        raise ValueError((name, key, run))
        print(name, case.get("error", "passed"), "-> verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=Path, default=SEED)
    parser.add_argument("--emulator")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        replay(([args.emulator] if args.emulator else []) + [args.seed.resolve()], Path(tmp))
