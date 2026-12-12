"""Paired Linux x64 builds with a fresh pair of executable files per observation."""

import argparse
import json
import os
import platform
import random
import subprocess
import tempfile
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path

from bench import selfhost
from bench.language import run as language
from bench.language.workloads import Case
from bootstrap.tests.targets.check_elf import check_elf

original = import_module("bench.agent.compiler-cost.run")
HERE = Path(__file__).resolve().parent
COUNTER = HERE.parent / "placement/count.c"
OLD = "480db0b7a6bc1c0ae857938c4f37f38d8ed22308"
NEW = "2e2fd1efbeabf23672d68e55b3c4fc8a7a614fd2"
TARGETS = (selfhost.X64, selfhost.ARM)
SEEDS = {t: f"bootstrap/seeds/oil-{t}" for t in TARGETS}
SOURCE = "bootstrap/oil.oil"
COPIES, WARMUPS, STEADY = 64, 2, 6
SHUFFLES = (29137, 29138)


def project(name, parts=16, width=48):
    """One callback in the entire project. Both controls print the same values."""
    common = """const ONE:u64=1;
record Box<T>(value:T,flag:bool);
enum Event{Data(u64),End(bool)}
fn mark<T>(row:Box<T>)->Box<T>{Box(flag:true,..row)}
fn unwrap(x:option<u64>)->u64{match x{some(n){n}none{0}}}
fn inc(x:u64)->u64{wrap_add(x,1)}
"""
    if name == "direct":
        common += "fn apply(x:u64)->u64{inc(x)}\n"
        first = "apply(41)"
    else:
        common += "fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}\n"
        first = "apply(inc,41)"
    main = [f"fn main()->unit needs{{stdout}}{{print({first});"]
    expected = [42]
    modules = {}
    for part in range(parts):
        lines = []
        for i in range(part * width, (part + 1) * width):
            n = i % 4
            event = f"Event.Data({n})" if i % 5 else "Event.End(true)"
            main.append(f"print(unwrap(route{i}({event},84)));")
            expected.append(84 // n if n and i % 5 else 0)
            lines.append(
                f"fn route{i}(event:Event,dividend:u8)->option<u64>{{match event{{"
                f"Event.Data(n) if {'ONE<=n' if i % 2 else 'n>=ONE'}"
                "{some(mark(Box(dividend/n,false)).value)} Event.End(b){none} Event.Data(n){none}}}"
            )
        modules[f"part{part:02}.oil"] = ("\n".join(lines) + "\n").encode()
    entry = {"main.oil": ("\n".join(main) + "\n}\n").encode()}
    files = {"types.oil": common.encode()}
    files.update(modules | entry if name == "ordered" else entry | modules)
    return Case(name, files, "".join(f"{v}\n" for v in expected).encode())


def prepare(work):
    compilers = {}
    for revision in (OLD, NEW):
        root = work / revision
        selfhost.archive(root, revision, {"bootstrap/SHA256SUMS", SOURCE, *SEEDS.values()})
        entries = (root / "bootstrap/SHA256SUMS").read_text().splitlines()
        info = {"source": original.identity((root / SOURCE).read_bytes())}
        for target, path in SEEDS.items():
            data = (root / path).read_bytes()
            check_elf(data, target)
            info[target] = original.identity(data)
            if entries.count(f"{selfhost.sha(data)}  seeds/oil-{target}") != 1:
                raise ValueError(f"{revision}: wrong {target} seed")
        (root / original.SEED).chmod(0o700)
        compilers[revision] = info
    cases = [
        Case("tiny", {"main.oil": b"fn main()->unit needs{stdout}{print(42)}\n"}, b"42\n"),
        project("small", 1, 2), project("mixed"), project("direct"), project("ordered"),
        Case("oil", {"oil.oil": (work / NEW / SOURCE).read_bytes()}, b""),
    ]
    language.prepare(work, {c.name: c for c in cases})
    inputs = {c.name: {"files": list(c.files), **original.identity(b"\n".join(c.files.values())),
                       "stdout": None if c.name == "oil" else original.identity(c.stdout)}
              for c in cases}
    jobs = {f"{c.name}/{target}": (c, target) for c in cases for target in TARGETS}
    return jobs, {"compilers": compilers, "inputs": inputs, "before": OLD, "after": NEW}


def preflight(work, jobs):
    images = {}
    for job, (case, target) in jobs.items():
        directory = work / case.name
        for revision in (OLD, NEW):
            _, data = language.invoke(work / revision / original.SEED, directory, case, target)
            check_elf(data, target)
            if case.name == "oil":
                if data != (work / NEW / SEEDS[target]).read_bytes():
                    raise ValueError(f"{job} did not reproduce the new seed")
            elif revision == OLD:
                prefix = language.runner(target, selfhost.X64)
                language.execute(directory, prefix, target, case, data)
            if data != images.setdefault(job, data):
                raise ValueError(f"{job} images differ")
            (directory / "image").unlink()
    return images


def schedule(jobs, shuffle):
    # One block contains all jobs. Balance file creation and first run as a
    # factorial design per job, independently from the repeated launch order.
    rng = random.Random(shuffle)
    pairs = {}
    for job in jobs:
        design = ["AA", "AB", "BA", "BB"] * (COPIES // 4)
        rng.shuffle(design)
        for block, (created, first) in enumerate(design):
            warm = rng.choices("AB", k=WARMUPS)
            steady = rng.sample("AB" * (STEADY // 2), STEADY)
            pairs[block, job] = [block, job, created, first + "".join(warm + steady), rng.choice("AB")]
    return [pairs[i, job] for i in range(COPIES) for job in rng.sample(list(jobs), len(jobs))]


def ordered(first):
    return "AB" if first == "A" else "BA"


def count_build(helper, compiler, directory, case, target):
    line = subprocess.check_output([helper, compiler, *case.arguments(target)], cwd=directory,
                                   env={}, stdin=subprocess.DEVNULL)
    counts = list(map(int, line.split()))
    if len(counts) != 5:
        raise ValueError("expected five hardware counts")
    return counts


def measure(work, jobs, images, rows, counters):
    seeds = {s: (work / rev / original.SEED).read_bytes() for s, rev in zip("AB", (OLD, NEW))}
    inodes = set()
    pairs = []
    for i, (_, _, created, _, _) in enumerate(rows):
        paths = {s: work / f"oil-{i:04}-{s}" for s in "AB"}
        for s in ordered(created):
            path = paths[s]
            with path.open("xb") as file:
                file.write(seeds[s])
            path.chmod(0o700)
            inode = path.stat().st_ino
            if inode in inodes or path.read_bytes() != seeds[s]:
                raise ValueError(f"failed to make independent copy {path}")
            inodes.add(inode)
        pairs.append(paths)

    def build(i, side, count=False):
        job = rows[i][1]
        case, target = jobs[job]
        directory = work / case.name
        path = pairs[i][side]
        image = directory / "image"
        if count:
            value = count_build(work / "count", path, directory, case, target)
            data = image.read_bytes()
        else:
            value, data = language.invoke(path, directory, case, target)
        if data != images[job]:
            raise ValueError(f"unexpected {job} output from {path}")
        image.unlink()
        return value

    for i, row in enumerate(rows):
        times = {"A": [], "B": []}
        for first in row[3]:
            for s in ordered(first):
                times[s].append(build(i, s))
        row.extend([times["A"], times["B"]])
    if counters:
        for i, row in enumerate(rows):
            values = {s: build(i, s, count=True) for s in ordered(row[4])}
            row.extend([values["A"], values["B"]])


def stamp():
    return {"utc": datetime.now(timezone.utc).isoformat(), "load1": os.getloadavg()[0]}


def collect(work, report, args):
    jobs, inputs = prepare(work)
    images = preflight(work, jobs)
    if args.counters:
        subprocess.run(["cc", "-O2", COUNTER, "-o", work / "count"], check=True)
    env = original.environment(work, args.core)
    env["isolated_cpus"] = Path("/sys/devices/system/cpu/isolated").read_text().strip()
    rows = schedule(jobs, args.shuffle)
    report.update(inputs, schema="oil.guard-cost.v1", environment=env, shuffle=args.shuffle,
                  outputs={key: original.identity(data) for key, data in images.items()},
                  clock="perf_counter_ns", copies=COPIES, warmups=WARMUPS, steady=STEADY,
                  counter_sha256=selfhost.sha(COUNTER.read_bytes()) if args.counters else None,
                  start=stamp(), rows=rows)
    measure(work, jobs, images, rows, args.counters)
    report["end"] = stamp()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new report, never overwritten")
    parser.add_argument("--core", type=int, default=8)
    parser.add_argument("--shuffle", type=int, choices=SHUFFLES, default=SHUFFLES[0])
    parser.add_argument("--counters", action="store_true", help="also count user events after timing")
    args = parser.parse_args()
    if (platform.system() != "Linux" or language.HOST != selfhost.X64
            or args.core not in os.sched_getaffinity(0)):
        parser.error("requires Linux x64 and an available logical CPU")
    os.sched_setaffinity(0, {args.core})
    if os.sched_getaffinity(0) != {args.core}:
        parser.error("CPU pinning failed")
    with tempfile.TemporaryDirectory(prefix="oil-guards-") as tmp, args.output.open("x") as out:
        report = {}
        try:
            collect(Path(tmp).resolve(), report, args)
        except Exception as exc:
            report["failure"] = str(exc)
            raise
        finally:
            rows = report.pop("rows", [])
            # One line per matched copy pair for inspection and small diffs.
            out.write(json.dumps(report, allow_nan=False, indent=2)[:-2] + ',\n  "rows": [\n')
            out.write(",\n".join("    " + json.dumps(row, separators=(",", ":")) for row in rows))
            out.write("\n  ]\n}\n")


if __name__ == "__main__":
    main()
