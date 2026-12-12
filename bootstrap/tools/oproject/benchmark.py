"""Time locked focused tests. Run outside verify.sh, with an idle machine."""

import argparse
import json
import statistics
import subprocess
import tempfile
import time
from pathlib import Path


DRIVER = Path(__file__).resolve().with_name("oproject")


def tree(name, leaves):
    # A balanced call tree keeps stack depth small on both architectures.
    for i in range(2 * leaves - 1, 0, -1):
        body = "1" if i >= leaves else f"wrap_add({name}{2*i}(),{name}{2*i+1}())"
        yield f"fn {name}{i}()->u64{{{body}}}\n"


def measure(folder, leaves, others, rounds):
    folder.mkdir()
    (folder / "Oil.pack").write_text("root demo\npackage demo\nsource app.oil\n")
    source = "".join(tree("selected", leaves)) + "".join(tree("other", others))
    source += f"fn test_sum()->bool{{selected1()=={leaves}}}\nfn main()->unit{{}}\n"
    args = [DRIVER, "test", "--only", "test_sum"]
    times = {label: [] for label in ("disabled", "cold", "edited", "warm")}

    def timed(label, cache=None):
        flags = ["--cache-dir", cache] if cache else []
        start = time.perf_counter_ns()
        raw = subprocess.check_output([*args, *flags], cwd=folder, timeout=30)
        elapsed = (time.perf_counter_ns() - start) / 1_000_000
        report = json.loads(raw)
        assert report["locked"] and report["suite"]["passed"] == 1
        if cache:
            assert report["cache"]["hit"] == (label == "warm"), report
            assert report["cache"]["runner"]["hit"] == (label != "cold"), report
        if iteration:
            times[label].append(elapsed)
        return report["suite"]

    for iteration in range(rounds + 1):
        # A different, valid declaration forces a new full-project check.
        (folder / "app.oil").write_text(source + f"fn edit()->u64{{{iteration}}}\n")
        (folder / "Oil.lock").write_bytes(subprocess.check_output([DRIVER, "lock"], cwd=folder))
        expected = timed("disabled")
        cold = timed("cold", f"cold-{iteration}")
        edited = timed("edited" if iteration else "cold", "shared")
        warm = timed("warm", "shared")
        assert cold == edited == warm == expected
    return [statistics.median(samples) for samples in times.values()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=11)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    print("Median ms       disabled      cold    edited      warm")
    with tempfile.TemporaryDirectory() as tmp:
        for label, selected, other in [("tiny", 1, 1), ("narrow", 1, 4096), ("wide", 4096, 2048)]:
            durations = measure(Path(tmp) / label, selected, other, args.rounds)
            print(f"{label:14}" + "".join(f"{ms:10.1f}" for ms in durations))
