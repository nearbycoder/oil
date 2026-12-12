"""Check timed outputs on regular files for three DEFLATE workloads."""
import random
import statistics
import subprocess
import tempfile
import time
import zlib
from pathlib import Path

from verify import HERE, HOST, SOURCES
from streams import raw


def main():
    rng = random.Random(1511951)
    size = 1024 * 1024
    text = b"records with repeated keys and only a few values 1 2 3\n"
    labels = [f"record:{i:04d};value={i % 13:02d}\n".encode() for i in range(512)]
    records = b"".join(rng.choices(labels, k=1 + size // len(labels[0])))[:size]
    workloads = {
        "stored": (rng.randbytes(size), 0, zlib.Z_DEFAULT_STRATEGY),
        "literals": (bytes(rng.randrange(16) for _ in range(size)), 6, zlib.Z_HUFFMAN_ONLY),
        "records": (records, 6, zlib.Z_DEFAULT_STRATEGY),
        "matches": ((text * (1 + size // len(text)))[:size], 6, zlib.Z_DEFAULT_STRATEGY),
    }
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "inflate"
        seed = HERE.parents[1] / "seeds" / f"oil-linux-{HOST}"
        subprocess.run([seed, "build", *SOURCES, "tests/decode.oil", "-o", exe],
                       cwd=HERE, check=True, timeout=20)
        for mode, (source, level, strategy) in workloads.items():
            data = raw(source, level, strategy)
            if zlib.decompress(data, -15) != source:
                raise AssertionError("invalid reference stream")
            (Path(tmp) / mode).write_bytes(data)
        trials = {mode: [] for mode in workloads}
        for i in range(12):
            for mode in rng.sample(list(workloads), len(workloads)):
                with (Path(tmp) / mode).open("rb") as f:
                    start = time.perf_counter_ns()
                    result = subprocess.run([exe], stdin=f, capture_output=True, timeout=20, check=True)
                    elapsed = time.perf_counter_ns() - start
                    if result.stdout != workloads[mode][0] or result.stderr:
                        raise AssertionError(f"wrong {mode} output")
                    if i:
                        trials[mode].append(elapsed)
        for mode, samples in trials.items():
            print(f"linux-{HOST} {mode} 1 MiB output, {len(samples)} runs, "
                  f"median {statistics.median(samples) / 1e6:.3f} ms")


if __name__ == "__main__":
    main()
