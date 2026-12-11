"""Verify the checked-in medians and source identities, then print the Markdown tables."""

import hashlib
import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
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
study = json.loads((HERE / "results/linux-x86_64.json").read_text())
meta = study["environment"]
if set(study["results"]) != names.keys():
    raise ValueError("Update the workload labels")
for tool, digest in meta["sources"].items():
    if hashlib.sha256((HERE / f"programs/{tool}.oil").read_bytes()).hexdigest() != digest:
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
    ref = "gawk" if native == "awk" else native
    a, b, c = [tools[t]["median"][0] for t in ["oil", blood, native]]
    print(
        f"| [{names[key]}](programs/{program}.oil) | {program} {a:.3f} | {blood} {b:.3f} | {ref} {c:.3f} | {b / a:.2f}× |"
    )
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
