"""Generate the static Linux builtin inventory from the self-hosted compiler."""

import argparse
import hashlib
import json
from pathlib import Path
import runpy
import sys


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "builtins.json"
CATALOGUE = HERE.parent / "tools/olint/tests/catalogue.py"
# Type codes used by typename() and builtin_type() in oil.oil.
TYPES = {1: "u64", 2: "bool", 3: "bytes", 4: "unit", 5: "result", 6: "slice", 8: "i64"}


def generate():
    catalogue = runpy.run_path(str(CATALOGUE))
    source = catalogue["COMPILER"].read_bytes()
    effects, primitives = catalogue["contracts"](source.decode("utf-8"))
    metadata = {
        "schema": "oil.builtins.v1",
        "source": "bootstrap/oil.oil",
        "sourceSha256": hashlib.sha256(source).hexdigest(),
        "targets": ["linux-x64", "linux-arm64"],
        "capabilities": list(effects.values()),
    }
    entries = {}
    for name, args, ret, mask in primitives.values():
        entries[name] = {
            "name": name,
            "args": [] if args == "0" else [TYPES[int(code)] for code in args],
            "returns": TYPES[ret],
            "needs": [cap for bit, cap in effects.items() if mask & bit],
        }

    # callee() dispatches these spellings before ordinary function lookup.
    rows = list(entries.values())
    for alias in ("print", "write"):
        for suffix in ("1", "3"):
            name = alias + suffix
            rows.append({**entries[name], "name": alias, "aliasOf": name})
    rows.sort(key=lambda row: (row["name"], row.get("aliasOf", "")))

    # Keep each signature on one line for grep and small diffs.
    fields = [f'  "{key}": {json.dumps(value)}' for key, value in metadata.items()]
    lines = [json.dumps(row, separators=(",", ":")) for row in rows]
    fields.append('  "builtins": [\n    ' + ",\n    ".join(lines) + "\n  ]")
    return ("{\n" + ",\n".join(fields) + "\n}\n").encode("utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the inventory is missing or stale")
    args = parser.parse_args()
    expected = generate()
    if args.check:
        if not OUTPUT.is_file() or OUTPUT.read_bytes() != expected:
            sys.exit("Missing or stale builtins.json. Run python3 bootstrap/agent/generate.py")
        print("Linux builtin inventory matches bootstrap/oil.oil")
    else:
        OUTPUT.write_bytes(expected)
