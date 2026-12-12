"""Compare the seven freestanding stdin tasks with the two published Linux x64 builds."""

import argparse
from datetime import datetime, timezone
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile

from bench import run as suite, selfhost
from bootstrap.tests.targets.check_elf import check_elf

measure = import_module("bench.agent.apple-tools.measure")
HERE = Path(__file__).resolve().parent
# The results were published after the source commits. Pin the tree containing both.
REPORTS = "558679fc5c85dd555aae68dca145efaba0189108"
BUILDS = {
    "A": ("e3054759d8b0ba52b401adb38fde8b24b86e8359", "history/freestanding-recovery-3.json"),
    "B": ("caa5c3639a8efce0195747da5e53b15411227d4c", "freestanding.json"),
}
TASKS = ("count", "dense", "numbered", "paths", "names", "tsv", "sum")
TOOLS = ("ogrep", "ojq", "oawk")
CPU = 11
SCREEN = (64, (("null", 73547), ("file", 44577), ("file", 868660), ("null", 326591)))
REPEAT = (256, (("null", 20261212),))
ENV = {"LC_ALL": "C", "PATH": "/usr/bin"}
SEED = "seeds/oil-linux-x64"


def blob(revision, path):
    return subprocess.check_output(
        ["git", "--no-replace-objects", "show", f"{revision}:{path}"],
        cwd=suite.ROOT, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
    )


def plan(pairs):
    """Bind each command and image to its run, including repeated tool entries."""
    builds, cases, inputs = {}, {}, {}
    for side, (revision, filename) in BUILDS.items():
        path = "bench/results/" + filename
        raw = blob(REPORTS, path)
        record = json.loads(raw)
        env = record["environment"]
        images = {}
        for name in TASKS:
            _, peer, flags, source = suite.CASES[name]
            tool = "o" + peer[1:]
            row = record["results"][name]
            oil = row["tools"]["oil"]
            if tool not in TOOLS or oil["command"] != [f"/lab/{tool}", *flags]:
                raise ValueError(f"{side}/{name}: wrong command")
            case = {"tool": tool, "args": flags, "stdin": source,
                    "stdout": {"bytes": row["output_bytes"], "sha256": row["sha256"]}}
            image = {"bytes": oil["executable_bytes"], "sha256": oil["executable_sha256"]}
            stdin = env["inputs"][source]
            if (cases.setdefault(name, case) != case or images.setdefault(tool, image) != image
                    or inputs.setdefault(source, stdin) != stdin):
                raise ValueError(f"{side}/{name}: inconsistent references")
        builds[side] = {
            "revision": revision, "report": path, "report_sha256": suite.sha(raw),
            "compiler_sha256": env["compiler_sha256"],
            "compiler_source_sha256": env["compiler_source_sha256"],
            "sources": {p: list(map(list, env["sources"][p].items())) for p in TOOLS},
            "images": images,
        }
    return {"reports_revision": REPORTS, "builds": builds, "inputs": inputs, "cases": cases,
            "target": "linux-x64", "core": CPU, "child_env": ENV, "warmups": measure.WARMUPS,
            "pairs": pairs, "columns": ["wall_ns", "cpu_ns", "peak_rss_KiB"],
            "meter_sha256": suite.sha(blob(REPORTS, "bench/meter.c"))}


def build(root, spec):
    root.mkdir()
    revision = spec["revision"]

    def copy(path, digest):
        data = blob(revision, "bootstrap/" + path)
        if suite.sha(data) != digest:
            raise ValueError(f"{revision}: wrong source or seed at {path}")
        dest = root / path
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_bytes(data)
        return dest

    manifest = blob(revision, "bootstrap/SHA256SUMS").decode().splitlines()
    if [h for h, p in map(str.split, manifest) if p == SEED] != [spec["compiler_sha256"]]:
        raise ValueError(f"{revision}: seed manifest mismatch")
    seed = copy(SEED, spec["compiler_sha256"])
    seed.chmod(0o700)
    copy("oil.oil", spec["compiler_source_sha256"])
    compiler = root / "oil"
    subprocess.run([seed, "build", "oil.oil", "-o", compiler], cwd=root,
                   env={}, check=True, timeout=60)
    if compiler.read_bytes() != seed.read_bytes():
        raise ValueError(f"{revision}: compiler did not reproduce the seed")
    for tool, sources in spec["sources"].items():
        paths = [path for path, _ in sources]
        for path, digest in sources:
            copy(path, digest)
        subprocess.run([compiler, "build", *paths, "-o", tool], cwd=root,
                       env={}, check=True, timeout=60)
        data = (root / tool).read_bytes()
        check_elf(data, "linux-x64")
        if measure.identity(data) != spec["images"][tool]:
            raise ValueError(f"{revision}: {tool} differs from published executable")


def prepare(work, design):
    for side, spec in design["builds"].items():
        build(work / side, spec)
    suite.fixtures(work)
    for name, expected in design["inputs"].items():
        if measure.identity((work / name).read_bytes()) != expected:
            raise ValueError(f"stdin mismatch for {name}")
    outputs = {}
    for name, case in design["cases"].items():
        outputs[name] = (work / f"{name}.expected").read_bytes()
        if measure.identity(outputs[name]) != case["stdout"]:
            raise ValueError(f"stdout oracle mismatch for {name}")
    return outputs


def replay(work, design, outputs):
    for side in BUILDS:
        for name, case in design["cases"].items():
            command = ["./" + case["tool"], *case["args"]]
            with (work / case["stdin"]).open("rb") as source:
                proc = subprocess.run(command, cwd=work / side, env=ENV, stdin=source,
                                      capture_output=True, timeout=30, check=True)
            if proc.stderr or proc.stdout != outputs[name]:
                raise ValueError(f"{side}/{name}: replay output mismatch")


def schedule(seed, pairs):
    for jobs in measure.schedule(TASKS, pairs, seed):
        yield [(name, "AB" if first == "oil" else "BA") for name, first in jobs]


def invoke(work, case, side, expected):
    # Use the original C fork/exec/wait4 clock. It fails on any nonzero exit.
    with (work / case["stdin"]).open("rb") as source, (
        open(os.devnull, "wb") if expected is None else tempfile.TemporaryFile(dir=work)
    ) as out:
        result = subprocess.run(
            [work / "meter", "./" + case["tool"], *case["args"]], cwd=work / side, env=ENV,
            stdin=source, stdout=out, stderr=subprocess.PIPE, timeout=30, check=True,
        )
        if expected is not None:
            out.seek(0)
            if out.read() != expected:
                raise ValueError(f"{side}/{case['tool']}: timed stdout mismatch")
    # meter prints milliseconds to four decimals. Reject any extra stderr.
    if not re.fullmatch(rb"[0-9]+\.[0-9]{4} [0-9]+\.[0-9]{4} [0-9]+\n", result.stderr):
        raise ValueError(f"unexpected meter or command stderr: {result.stderr[:160]!r}")
    wall, cpu, rss = result.stderr.split()
    return [int(t.replace(b".", b"")) * 100 for t in (wall, cpu)] + [int(rss)]


def stamp():
    return {"utc": datetime.now(timezone.utc).isoformat(), "loadavg": list(os.getloadavg()),
            "affinity": sorted(os.sched_getaffinity(0))}


def collect(work, design, outputs, trials):
    meter = work / "meter.c"
    meter.write_bytes(blob(REPORTS, "bench/meter.c"))
    subprocess.run(["clang", "-O2", meter, "-o", work / "meter"], check=True)
    sys_cpu = Path(f"/sys/devices/system/cpu/cpu{CPU}")
    host = dict(selfhost.host(CPU), logical_cpus=os.cpu_count(),
                siblings=(sys_cpu / "topology/thread_siblings_list").read_text().strip(),
                governor=(sys_cpu / "cpufreq/scaling_governor").read_text().strip(),
                filesystem=subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
                clang=subprocess.check_output(["clang", "--version"], text=True).splitlines()[0])
    batches = []
    for sink, seed in trials:
        replay(work, design, outputs)
        batch = {"sink": sink, "seed": seed, "start": stamp(), "rounds": []}
        for jobs in schedule(seed, design["pairs"]):
            row = []
            for name, order in jobs:
                expected = outputs[name] if sink == "file" else None
                values = [invoke(work, design["cases"][name], side, expected) for side in order]
                row.append([name, order, *values])
            batch["rounds"].append(row)
        batch["end"] = stamp()
        replay(work, design, outputs)
        batches.append(batch)
    return {"plan": design, "host": host, "batches": batches}


def save(report, out):
    # Keep a complete shuffled round on one line for inspection and diffs.
    header = {key: report[key] for key in ("plan", "host")}
    out.write(json.dumps(header, indent=2)[:-2] + ',\n  "batches": [\n')
    for index, batch in enumerate(report["batches"]):
        if index:
            out.write(",\n")
        info = {key: batch[key] for key in ("sink", "seed", "start", "end")}
        out.write("    " + json.dumps(info, allow_nan=False)[:-1] + ', "rounds": [\n')
        out.write(",\n".join("      " + json.dumps(row) for row in batch["rounds"]))
        out.write("\n    ]}")
    out.write("\n  ]\n}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeat", action="store_true", help="run the 256-pair confirmation")
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires native Linux x64")
    if CPU not in os.sched_getaffinity(0):
        parser.error(f"CPU {CPU} unavailable")
    os.sched_setaffinity(0, {CPU})
    pairs, trials = REPEAT if args.repeat else SCREEN
    design = plan(pairs)
    with args.output.open("x") as out, tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        outputs = prepare(work, design)
        save(collect(work, design, outputs, trials), out)


if __name__ == "__main__":
    main()
