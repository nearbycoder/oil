"""Reproducible Linux stdin workloads for the standalone Oil core utilities."""

import argparse
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import tempfile
from itertools import groupby
from pathlib import Path

if __package__:
    from . import freestanding, gaps, run
else:
    import freestanding
    import gaps
    import run

BULK = "lib/streams/bulk.oil"
SOURCES = {
    "owc": [BULK, "tools/owc/main.oil"],
    "ohead": [BULK] + [f"tools/ohead/{part}.oil" for part in ("options", "stream", "headers", "omit", "main")],
    "otail": [BULK] + [f"tools/otail/{part}.oil" for part in ("options", "stream", "headers", "main")],
    "ocut": [
        BULK, "lib/utf8/codec.oil", "lib/utf8/packed.oil",
        "tools/ocut/options.oil", "tools/ocut/main.oil",
    ],
    "ouniq": ["lib/ascii.oil", "tools/ouniq/options.oil", "tools/ouniq/main.oil"],
    "opaste": ["tools/opaste/main.oil"],
    "otr": [BULK, "tools/otr/sets.oil", "tools/otr/delete.oil", "tools/otr/main.oil"],
}
ENV = {"LC_ALL": "C"}
SEED = 44577
WARMUPS = 2

# Every program receives the same non-seekable input. The final group is
# a singleton and the last paste pair has no partner.
CASES = {
    "line_count": ("wc", ["-l"]),
    "byte_count": ("wc", ["-c"]),
    "first_lines": ("head", ["-n", "10000"]),
    "first_bytes": ("head", ["-c", "1048576"]),
    "last_lines": ("tail", ["-n", "1000"]),
    "last_bytes": ("tail", ["-c", "65536"]),
    "cut_field": ("cut", ["-d,", "-f2"]),
    "cut_bytes": ("cut", ["-b", "1-8"]),
    "unique_count": ("uniq", ["-c"]),
    "duplicates": ("uniq", ["-d"]),
    "paste_pairs": ("paste", ["-", "-"]),
    "paste_serial": ("paste", ["-s", "-d,"]),
    "upper": ("tr", ["a-z", "A-Z"]),
    "delete_digits": ("tr", ["-d", "0-9"]),
}


def fixtures():
    """Generate expected bytes independently, including separators and padding."""
    rows = [
        f"item-{j:05},region-{j % 31:02},request {j % 257:03} accepted".encode()
        for j in range(16385)
        for _ in range(4 if j < 16384 else 1)
    ]

    def lines(records):
        return b"".join(line + b"\n" for line in records)

    source = lines(rows)
    groups = [(row, len(list(run))) for row, run in groupby(rows)]
    outputs = {
        "line_count": f"{len(rows)}\n".encode(),
        "byte_count": f"{len(source)}\n".encode(),
        "first_lines": lines(rows[:10000]),
        "first_bytes": source[:1048576],
        "last_lines": lines(rows[-1000:]),
        "last_bytes": source[-65536:],
        "cut_field": lines(row.split(b",")[1] for row in rows),
        "cut_bytes": lines(row[:8] for row in rows),
        "unique_count": lines(b"%7d " % count + row for row, count in groups),
        "duplicates": lines(row for row, count in groups if count > 1),
        "paste_pairs": lines(
            row + b"\t" + partner for row, partner in zip(rows[::2], rows[1::2] + [b""], strict=True)
        ),
        "paste_serial": b",".join(rows) + b"\n",
        "upper": source.upper(),
        "delete_digits": source.translate(None, b"0123456789"),
    }
    return source, outputs


def schedule(runs):
    """Shuffle all jobs by round. Alternate which side starts a pair."""
    rng = random.Random(SEED)
    first = {key: rng.randrange(2) for key in CASES}
    for i in range(WARMUPS + runs):
        order = list(CASES)
        rng.shuffle(order)
        for key in order:
            native, _ = CASES[key]
            sides = ("oil", native)
            if (first[key] + i) % 2:
                sides = sides[::-1]
            yield i - WARMUPS, key, sides


def invoke(lab, command, source, meter=None):
    # Both commands receive pipes even for seekable GNU shortcuts such as wc -c.
    argv = [lab / Path(command[0]).name, *command[1:]]
    timed = meter is not None
    child = subprocess.run(
        [meter, *argv] if timed else argv, cwd=lab, input=source, env=ENV,
        stdout=subprocess.DEVNULL if timed else subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=15, check=True,
    )
    if timed:
        sample = list(map(float, child.stderr.split()))
        gaps.check_measurements(sample, str(command))
        return sample
    if child.stderr:
        raise ValueError(f"{command} emitted a diagnostic: {child.stderr[:120]!r}")
    return child.stdout


def validate_outputs(lab, source, outputs):
    results = {}
    for key, (native, flags) in CASES.items():
        tools = {}
        expected = outputs[key]
        for role, name in (("oil", "o" + native), (native, native)):
            command = [f"./{name}", *flags]
            actual = invoke(lab, command, source)
            if actual != expected:
                raise ValueError(f"{key}/{name} output mismatch: {run.sha(actual)} vs {run.sha(expected)}")
            image = (lab / name).read_bytes()
            tools[role] = {
                "command": command, "executable_sha256": run.sha(image),
                "executable_bytes": len(image), "samples": [],
            }
        results[key] = {"output_bytes": len(expected), "sha256": run.sha(expected), "tools": tools}
    return results


def measure(lab, source, results, runs, meter):
    for index, key, sides in schedule(runs):
        for side in sides:
            tool = results[key]["tools"][side]
            sample = invoke(lab, tool["command"], source, meter)
            if index >= 0:
                tool["samples"].append(sample)
    for row in results.values():
        for tool in row["tools"].values():
            tool["median"] = [statistics.median(column) for column in zip(*tool["samples"])]


def verify_samples(report, expected):
    """Require exact workload, command, input, output and binary identities."""
    runs = report["environment"]["runs"]
    rows = report["results"]
    if rows.keys() != expected.keys():
        raise ValueError("missing or extra workloads")
    for key, row in expected.items():
        if rows[key]["tools"].keys() != row["tools"].keys():
            raise ValueError(f"{key}: unexpected participants")
        tools = {}
        for side, tool in row["tools"].items():
            saved = rows[key]["tools"][side]
            gaps.check_tool(saved, runs, f"{key}/{side}")
            tools[side] = {**tool, "samples": saved["samples"], "median": saved["median"]}
        if rows[key] != {**row, "tools": tools}:
            raise ValueError(f"{key}: changed command, executable or output")


def build(lab):
    build = freestanding.build_tools(lab / "build", lab, SOURCES, source_lists=SOURCES)
    versions = {}
    for name in SOURCES:
        native = name[1:]
        path = shutil.which(native)
        if not path:
            raise ValueError(f"missing native command {native}")
        shutil.copy(path, lab / native)
        versions[native] = subprocess.check_output(
            [lab / native, "--version"], text=True, env=ENV, timeout=10
        ).splitlines()[0]
    return {**build, "versions": versions}


def benchmark(lab, core, runs, saved=None):
    if type(runs) is not int or not 1 <= runs <= 1001:
        raise ValueError("expected 1 to 1001 rounds")
    source, outputs = fixtures()
    config = {
        "suite": "streams", "runs": runs, "warmups": WARMUPS,
        "seed": SEED, "columns": gaps.COLUMNS,
        "stdin": {"bytes": len(source), "sha256": run.sha(source)},
        "meter_sha256": run.sha((run.HERE / "meter.c").read_bytes()),
        **build(lab),
    }
    results = validate_outputs(lab, source, outputs)
    if saved is not None:
        if any(saved["environment"].get(k) != v for k, v in config.items()):
            raise ValueError("changed benchmark configuration, build or input")
        verify_samples(saved, results)
        return saved
    meter = lab / "meter"
    subprocess.run(["clang", "-O2", run.HERE / "meter.c", "-o", meter], check=True)
    affinity = os.sched_getaffinity(0)
    if core is None:
        core = min(affinity)
    if core not in affinity:
        raise ValueError(f"CPU {core} is unavailable")
    try:
        os.sched_setaffinity(0, {core})
        measure(lab, source, results, runs, meter)
    finally:
        os.sched_setaffinity(0, affinity)
    cpu = next(
        line.split(": ", 1)[-1] for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")
    )
    return {
        "environment": {**config, "platform": platform.platform(), "cpu": cpu, "core": core},
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int)
    parser.add_argument("--runs", type=int)
    parser.add_argument("--check", type=Path, help="rebuild and verify results without timing")
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires Linux x64")
    try:
        with tempfile.TemporaryDirectory(prefix="oil-streams-") as tmp:
            if args.check:
                if args.core is not None or args.runs is not None:
                    parser.error("--check takes no CPU or round overrides")
                saved = json.loads(args.check.read_bytes())
                benchmark(Path(tmp), None, saved["environment"]["runs"], saved)
                print(f"Verified {len(CASES)} piped workloads against GNU coreutils")
            else:
                results = benchmark(Path(tmp), args.core, 31 if args.runs is None else args.runs)
                print(json.dumps(results, indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
