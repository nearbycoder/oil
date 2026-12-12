"""Time locked project tests. Run outside verify.sh, with an idle machine."""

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
            if "runner" in report["cache"]:
                assert report["cache"]["runner"]["hit"] == (label != "cold"), report
            else:
                assert report["target"] == "macos-arm64" and others > 1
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


def edits(folder, leaves, others, rounds, focused):
    """Alternate pair order, using one continuing cache and no unchanged repeats."""
    folder.mkdir()
    (folder / "Oil.pack").write_text("root demo\npackage demo\nsource app.oil\n")
    source = "".join(tree("selected", leaves)) + "".join(tree("other", others))
    args = [DRIVER, "test"]
    if focused:
        args.extend(["--only", "test_sum"])
    samples = {"outside": [], "inside": []}
    previous = None
    for iteration in range(rounds + 1):
        for change in samples:
            # Change only the unused helper, then only the selected test.
            # Both changes are novel even when the assertion stays true.
            limit = leaves + iteration + int(change == "inside")
            (folder / "app.oil").write_text(
                source + f"fn edit()->u64{{{iteration}}}\n"
                f"fn test_sum()->bool{{selected1()<={limit}}}\nfn main()->unit{{}}\n")
            (folder / "Oil.lock").write_bytes(subprocess.check_output([DRIVER, "lock"], cwd=folder))
            reports, times = {}, {}
            for cached in (iteration % 2 == 0, iteration % 2 != 0):
                cmd = [*args, "--cache-dir", "shared"] if cached else args
                start = time.perf_counter_ns()
                raw = subprocess.check_output(cmd, cwd=folder, timeout=30)
                times[cached] = (time.perf_counter_ns() - start) / 1_000_000
                reports[cached] = json.loads(raw)
            cache = reports[True].pop("cache")
            assert reports[False] == reports[True] and reports[False]["suite"]["passed"] == 1
            assert not cache["hit"]
            if focused and "runner" in cache:
                hit = previous is not None and change == "outside"
                assert cache["runner"]["hit"] == hit
                assert (previous == cache["runner"]["key"]) == hit
                previous = cache["runner"]["key"]
            elif focused:
                assert reports[True]["target"] == "macos-arm64" and others > 1
            if iteration:
                samples[change].append((times[False], times[True], times[True] - times[False]))
    for change, rows in samples.items():
        yield change, [statistics.median(column) for column in zip(*rows)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=11)
    parser.add_argument("--edits", action="store_true",
                        help="pair clean and first cached tests after edits inside and outside the test graph")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    print("Median ms                   clean    cached     delta" if args.edits else
          "Median ms       disabled      cold    edited      warm")
    with tempfile.TemporaryDirectory() as tmp:
        for label, selected, other in [("tiny", 1, 1), ("narrow", 1, 4096), ("wide", 4096, 2048)]:
            if args.edits:
                for scope in ("full", "focused"):
                    folder = Path(tmp) / f"{label}-{scope}"
                    for change, durations in edits(folder, selected, other, args.rounds, scope == "focused"):
                        print(f"{label:7}{scope:9}{change:7}" + "".join(f"{ms:10.1f}" for ms in durations))
                continue
            durations = measure(Path(tmp) / label, selected, other, args.rounds)
            print(f"{label:14}" + "".join(f"{ms:10.1f}" for ms in durations))
