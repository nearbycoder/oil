"""Measure compiler round trips independently of the tool workloads."""

import json
import platform
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OIL = ROOT / "target/release/oil"
SAMPLE = ROOT / "examples/flight.oil"


def measure(fn, repeats):
    samples = []
    for i in range(repeats + 2):
        start = time.perf_counter_ns()
        fn(i)
        elapsed = (time.perf_counter_ns() - start) / 1e6
        if i >= 2:
            samples.append(round(elapsed, 5))
    return {"median_ms": statistics.median(samples), "wall_ms": samples}


def run():
    # Every request includes the full source. Alternate the result of f0.
    body = "".join(f"fn f{i}(x:u64)->u64{{(x%1024)+{i}}}\n" for i in range(1, 1000))
    sources = [f"fn f0(x:u64)->u64{{(x%1024)+{k}}}\n" + body for k in [1, 2]]
    requests = [(json.dumps({"source": s, "summary": True}) + "\n").encode() for s in sources]
    results = {
        "platform": platform.platform(),
        "definitions": 1000,
        "bytes": len(sources[0]),
        "warmups": 2,
    }
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "module.oil"
        path.write_text(sources[0])

        def invoke(*args):
            subprocess.run([OIL, *args], stdout=subprocess.DEVNULL, check=True)

        results["fresh_process_check"] = measure(lambda _: invoke("check", path), 31)
        with subprocess.Popen(
            [OIL, "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as proc:

            def check(i):
                proc.stdin.write(requests[i % 2])
                proc.stdin.flush()
                r = json.loads(proc.stdout.readline())
                if not r["ok"] or r["reused"] != (999 if i else 0):
                    raise RuntimeError(r)

            results["edit_round_trip"] = measure(check, 51)
            proc.stdin.close()
        for target in ["native", "wasm"]:
            output = Path(tmp) / "flight"

            def build(_, target=target, output=output):
                output.unlink(missing_ok=True)
                invoke("build", SAMPLE, "--target", target, "-o", output)

            results[target + "_flight"] = measure(build, 11)
            results[target + "_flight"]["bytes"] = output.stat().st_size
    return results


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
