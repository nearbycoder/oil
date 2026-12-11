"""Optional local timing study. Verify each measured CRC against zlib."""
import random
import statistics
import subprocess
import tempfile
import time
import zlib
from pathlib import Path

from verify import HERE, HOST, SEEDS


def main():
    with tempfile.TemporaryDirectory() as tmp:
        rng = random.Random(412)
        exe = Path(tmp) / "crc"
        source = Path(tmp) / "data"
        raw = rng.randbytes(1048576)
        source.write_bytes(raw)
        expected = f"{zlib.crc32(raw)}\n".encode()
        subprocess.run([SEEDS / f"oil-linux-{HOST}", "build", "common.oil", "checksum.oil",
                        "tests/crc-bench.oil", "-o", exe], cwd=HERE, check=True, timeout=10)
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
                        raise AssertionError((mode, proc, expected))
                    if iteration:
                        results[mode].append(elapsed)
        for mode, times in results.items():
            print(f"linux-{HOST} {mode} 1 MiB CRC-32, {len(times)} trials, "
                  f"median {statistics.median(times) / 1e6:.3f} ms")


if __name__ == "__main__":
    main()
