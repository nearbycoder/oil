"""Compare symbols with Oil's checker and JSON bytes between CPU targets."""
import json
from pathlib import Path
import re
import subprocess
import sys

compiler, index, emulator, other, *project = sys.argv[1:]
programs = [
    ["oil.oil"], project, ["bounds.oil"], ["divisors.oil"], ["effects.oil"],
    ["result-fold.oil"], ["smoke.oil"], ["snapshots.oil"], ["while.oil"],
]
count = 0
for files in programs:
    raw = subprocess.check_output([compiler, "check", "--json", *files], timeout=15)
    check = json.loads(raw)
    assert check["ok"] and check["schema"] == "oil.check.v1", check
    parts = [Path(file).read_bytes() for file in files]
    combined = b"\n".join(parts)
    for flags in [["--calls", "--unresolved", "--arguments", "--locals"], ["--graph"]]:
        cmd = [*flags, *files]
        output = subprocess.check_output([index, *cmd], timeout=15)
        if emulator:
            cross = subprocess.check_output([emulator, other, *cmd], timeout=15)
            assert output == cross, (files, flags)
        doc = json.loads(output)
        assert doc["bytes"] == len(combined)
        assert doc["total"] == doc["matched"] == len(doc["declarations"]) == check["count"]
        for expected_id, symbol in enumerate(doc["declarations"]):
            assert symbol["id"] == expected_id
            source = combined[symbol["start"]:symbol["end"]]
            assert re.match(rb"^(?:export\s+)?fn\s+" + symbol["name"].encode() + rb"\s*\(", source)
            assert source.endswith(b"}")
            for call in symbol.get("calls", []):
                if call["kind"] == "call":
                    target = doc["declarations"][call["target"]]
                    assert len(call["arguments"]) == len(target["parameters"]), (files, call, target)
                    assert combined[call["callEnd"] - 1] == ord(")")
                    prev = call["location"]["combinedByte"]
                    for a, b in call["arguments"]:
                        assert prev < a < b < call["callEnd"]
                        prev = b
            for site in [symbol, *symbol["parameters"], *symbol.get("locals", []), *symbol.get("calls", [])]:
                loc = site["location"]
                part = parts[loc["file"]]
                assert part[loc["byte"]:loc["endByte"]] == site["name"].encode()
                assert doc["files"][loc["file"]]["start"] + loc["byte"] == loc["combinedByte"]
                assert part.count(b"\n", 0, loc["byte"]) + 1 == loc["line"]
                assert loc["byte"] - part.rfind(b"\n", 0, loc["byte"]) == loc["column"]
    count += check["count"]
print(f"Matched Oil's checker on {count} declarations from {len(programs)} programs")
