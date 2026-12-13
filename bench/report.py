"""Verify the checked-in medians and source identities, then print the Markdown tables."""

import argparse
import hashlib
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# The archived hosted commands predate the 0.3.0 version banners. Recreate
# exactly those source bytes for the original hashes. No timed inputs changed.
OLD_BANNERS = {
    "ogrep": b'print("ogrep (Oil) 0.1.0")',
    "ofd": b'print("ofd 0.1.0")',
    "odu": b'print("odu (Oil) 0.1.0")',
    "ojq": b'print("ojq (Oil 0.1, libjq)")',
}


def command_hash(path, tool, expected):
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest == expected or path.name != "main.oil" or tool not in OLD_BANNERS:
        return digest
    old = OLD_BANNERS[tool]
    current = old.replace(b"0.1" if tool == "ojq" else b"0.1.0", b"0.3.0")
    if data.count(current) != 1:
        return digest
    archived = hashlib.sha256(data.replace(current, old, 1)).hexdigest()
    if archived == expected:
        print(f"{tool}: archived source verified after restoring its version banner", file=sys.stderr)
    return archived


names = {
    "count": "Count, 1 in 17",
    "dense": "Count, 1 in 2",
    "numbered": "Numbered lines",
    "find": "List .rs files",
    "allfiles": "List regular files",
    "usage": "Allocated KiB",
    "apparent": "Apparent bytes",
    "paths": "JSON paths",
    "names": "JSON names",
    "tsv": "Sum TSV column 1",
    "sum": "Sum CSV column 3",
}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--cli", action="store_true", help="validate general commands and their native arguments"
)
cli = parser.parse_args().cli
study = json.loads(
    (HERE / ("results/commands.json" if cli else "results/linux-x86_64.json")).read_text()
)
meta = study["environment"]
if set(study["results"]) != names.keys():
    raise ValueError("Update the workload labels")
for tool, digest in meta["sources"].items():
    if cli:
        actual = {
            p.name: command_hash(p, tool, digest.get(p.name))
            for p in (HERE.parent / "tools" / tool).iterdir()
            if p.suffix in {".oil", ".h"}
        }
    else:
        actual = hashlib.sha256((HERE / f"programs/{tool}.oil").read_bytes()).hexdigest()
    if actual != digest:
        raise ValueError(f"Measured program changed: {tool}")

print("| Workload | Oil | Blood | Native | Blood / Oil |")
print("|---|---:|---:|---:|---:|")
for key, row in study["results"].items():
    tools = row["tools"]
    for t in tools.values():
        if len(t["samples"]) != meta["runs"] or t["median"] != list(
            map(statistics.median, zip(*t["samples"], strict=True))
        ):
            raise ValueError(f"Invalid samples: {key}")
    program = Path(tools["oil"]["command"][0]).name
    if program not in meta["sources"]:
        raise ValueError(program)
    blood = "b" + program[1:]
    (native,) = tools.keys() - {"oil", blood}
    if cli and tools["oil"]["command"][1:] != tools[native]["command"][1:]:
        raise ValueError(f"Arguments differ on {key}")
    ref = "gawk" if native == "awk" else native
    a, b, c = [tools[t]["median"][0] for t in ["oil", blood, native]]
    link = f"../tools/{program}/main.oil" if cli else f"programs/{program}.oil"
    print(
        f"| [{names[key]}]({link}) | {program} {a:.3f} | {blood} {b:.3f} | {ref} {c:.3f} | {b / a:.2f}× |"
    )
if cli:
    raise SystemExit(0)
print()
compiler = json.loads((HERE / "results/compiler.json").read_text())
print("| Operation | Samples | Median |")
print("|---|---:|---:|")
for op, label in [
    ("fresh_process_check", "Fresh check of 1,000 independent functions"),
    ("edit_round_trip", "One edit, 999 checks reused"),
    ("native_flight", "Native flight example, including Clang"),
    ("wasm_flight", "Wasm flight example, including linking"),
]:
    data = compiler[op]
    samples = data["wall_ms"]
    if statistics.median(samples) != data["median_ms"]:
        raise ValueError(op)
    print(f"| {label} | {len(samples)} | {data['median_ms']:.3f} ms |")
