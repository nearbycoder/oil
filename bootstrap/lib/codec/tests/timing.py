"""Optional timings. Check every CRC and Base64 output independently."""
import base64
import random
import statistics
import subprocess
import tempfile
import time
import zlib
from pathlib import Path

from verify import HERE, HOST, SEEDS


def measure(name, sources, raw, expected):
    with tempfile.TemporaryDirectory() as tmp:
        rng = random.Random(412)
        exe = Path(tmp) / "codec"
        source = Path(tmp) / "data"
        source.write_bytes(raw)
        subprocess.run([SEEDS / f"oil-linux-{HOST}", "build", "common.oil", *sources,
                        "-o", exe], cwd=HERE, check=True, timeout=10)
        results = {"direct": [], "table": []}
        with source.open("rb") as f:
            for iteration in range(22):
                for mode in rng.sample(list(results), len(results)):
                    f.seek(0)
                    start = time.perf_counter_ns()
                    proc = subprocess.run([exe, mode], stdin=f, capture_output=True,
                                          timeout=20, check=True)
                    elapsed = time.perf_counter_ns() - start
                    if proc.stdout != expected or proc.stderr:
                        raise AssertionError((name, mode, proc.stderr, len(proc.stdout)))
                    if iteration:
                        results[mode].append(elapsed)
        for mode, times in results.items():
            print(f"linux-{HOST} {mode} 1 MiB {name}, {len(times)} trials, "
                  f"median {statistics.median(times) / 1e6:.3f} ms")


def main():
    raw = random.Random(412).randbytes(1048576)
    measure("CRC-32", ["checksum.oil", "tests/crc-bench.oil"], raw, f"{zlib.crc32(raw)}\n".encode())
    measure("Base64", ["base64.oil", "base64-table.oil", "tests/base64-bench.oil"],
            raw, base64.b64encode(raw))


if __name__ == "__main__":
    main()
