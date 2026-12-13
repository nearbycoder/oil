"""Save checked Linux host measurements in a fresh JSON report."""
import argparse
import hashlib
import json
import os
import platform
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import BOOT, HERE, HOST, ROOT, build, image


def digest(data):
    return hashlib.sha256(data).hexdigest()


def measure(work):
    test = HERE / "repeat.oil"
    program = build(work, test, {HOST: []})[HOST]
    rows = [(i, struct.pack("<Q", i) + bytes(range(8, 256))) for i in range(16)]
    before = image(rows)
    rows[-1] = (15, struct.pack("<QQ", 15, 31) + bytes(range(16, 256)))
    after = image(rows)
    database = work / "bench.kv"
    operations = {"read": 16384, "write": 32, "reopen": 32, "restart": 16}
    samples = {name: [] for name in operations}
    for run in range(11):
        for mode in operations:
            database.write_bytes(before)
            launches = operations[mode] if mode == "restart" else 1
            start = time.perf_counter_ns()
            for _ in range(launches):
                p = subprocess.run([*program, mode], cwd=work, check=True,
                                   timeout=30, capture_output=True)
                assert not p.stderr and (mode != "restart" or p.stdout == b"0\n"), p
            elapsed = time.perf_counter_ns() - start if mode == "restart" else int(p.stdout)
            assert elapsed > 0 and database.read_bytes() == (after if mode == "write" else before)
            if run:
                samples[mode].append(elapsed)

    results = {}
    for mode, values in samples.items():
        us = round(statistics.median(values) / operations[mode] / 1000, 3)
        results[mode] = {"operations": operations[mode], "batchNs": values, "medianUsPerOp": us}
        print(f"{mode}  {us} us per operation (median batch)")
    seed = BOOT / "seeds" / f"oil-linux-{HOST}"
    return {
        "schema": "oil.store.local.v1", "target": f"linux-{HOST}",
        "kernel": platform.release(), "affinity": sorted(os.sched_getaffinity(0)),
        "python": platform.python_version(), "compiler": seed.name,
        "seedSha256": digest(seed.read_bytes()), "flags": ["--checked"],
        "sources": {p.name: digest(p.read_bytes()) for p in (ROOT / "store.oil", test)},
        "imageSha256": digest(program[-1].read_bytes()),
        "inputSha256": digest(before), "writeOutputSha256": digest(after),
        "keys": 16, "bytesPerValue": 256, "warmupBatches": 1, "samples": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable Python assertions")
    with tempfile.TemporaryDirectory() as tmp:
        report = measure(Path(tmp).resolve())
    with args.report.open("x") as output:
        json.dump(report, output, indent=2)
        output.write("\n")
