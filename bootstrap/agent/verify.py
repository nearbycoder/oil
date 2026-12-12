"""Type-check every published signature and its required effects with a Linux seed."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile


def probe(index, row, omit=None):
    names = [f"x{i}" for i in range(len(row["args"]))]
    params = ",".join(f"{n}:{t}" for n, t in zip(names, row["args"]))
    needs = ",".join(cap for cap in row["needs"] if cap != omit)
    clause = f" needs {{{needs}}}" if needs else ""
    call = f'{row["name"]}({",".join(names)})'
    return f'fn probe{index}({params})->{row["returns"]}{clause} {{ {call} }}'


def verify(seed, path):
    rows = json.loads(Path(__file__).with_name("builtins.json").read_bytes())["builtins"]

    def check(source, error=None):
        path.write_text(source + "\nfn main()->unit{}\n", encoding="utf-8")
        run = subprocess.run([seed, "check", "--json", path], capture_output=True, timeout=15)
        if run.returncode != (2 if error else 0):
            raise AssertionError((source, run.stdout, run.stderr))
        report = json.loads(run.stdout)
        if error and report["diagnostics"][0]["code"] != error:
            raise AssertionError((source, report))
        return report

    report = check("\n".join(probe(i, row) for i, row in enumerate(rows)))
    # The compiler counts one token per registered builtin plus EOF.
    registered = report["tokenSlots"] - report["tokens"] - 1
    if registered != sum("aliasOf" not in row for row in rows):
        raise AssertionError(f"Seed registered {registered} builtins")
    for i, row in enumerate(rows):
        for cap in row["needs"]:
            check(probe(i, row, omit=cap), "effect")
    for name in ("print", "write"):
        check(f"fn probe()->unit needs {{stdout}} {{ {name}(false) }}", "check")
    print(f"Checked {registered} registrations, {len(rows) - registered} overloads and required effects")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path, help="Path to the Linux seed matching this host")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        verify(args.seed.resolve(), Path(folder) / "probe.oil")
