"""Pair fresh and cached oproject tests on the same sequence of locked snapshots."""

import argparse
import json
import os
import platform
import random
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import cases
from .oracle import History, PROJECT, ROOT, errors, make_lock, outcome, require, sha, snapshots

HERE = Path(__file__).resolve().parent
DRIVER = ROOT / "bootstrap/tools/oproject/oproject"
SEED = ROOT / "bootstrap/seeds/oil-linux-x64"
TRACES = {"stock": cases.stock, "wide": cases.wide}
SCHEMA = "oil.agent.incremental.v1"
COLUMNS = ["first", "edit_ns", "lock_ns", "fresh_ns", "cached_ns", "control_ns"]
WARMUPS = 2
SHUFFLE = 73547


def timed(app, *args):
    start = time.perf_counter_ns()
    proc = subprocess.run(args, cwd=app, capture_output=True, timeout=30)
    return proc, time.perf_counter_ns() - start


def decode(proc):
    if proc.stderr:
        raise ValueError(f"{proc.args} wrote to stderr: {proc.stderr!r}")
    return dict(exit=proc.returncode, report=json.loads(proc.stdout))


def control(app, step):
    # The full-suite guard cannot be combined with --only. Capture its input
    # from a real successful locked command in this very round.
    baseline = app.parent / "before.json"
    if step.name == "cold":
        proc, elapsed = timed(app, DRIVER, "test", "--locked")
        baseline.write_bytes(proc.stdout)
    elif step.guard:
        proc, elapsed = timed(app, DRIVER, "test", "--locked", "--baseline", baseline)
    elif step.stage == "check":
        proc, elapsed = timed(app, SEED, "check", "--json", "--all", *cases.SOURCES)
    else:
        return None, None
    return decode(proc), elapsed


def apply_edits(app, step, files, lock, refresh):
    edit_ns = lock_ns = None
    if step.edits:
        start = time.perf_counter_ns()
        for path in dict.fromkeys(path for path, _, _ in step.edits):
            (app / path).write_bytes(files[path])
        edit_ns = time.perf_counter_ns() - start
    if refresh:
        start = time.perf_counter_ns()
        proc = subprocess.run([DRIVER, "lock"], cwd=app, check=True, capture_output=True, timeout=30)
        (app / "Oil.lock").write_bytes(proc.stdout)
        lock_ns = time.perf_counter_ns() - start
        if proc.stderr:
            raise ValueError(proc.stderr)
    if (app / "Oil.lock").read_bytes() != lock:
        raise ValueError(f"{step.name}: unexpected lock contents")
    return edit_ns, lock_ns


def pair(app, step, first):
    args = [DRIVER, "test", "--locked"]
    for name in step.only:
        args.extend(("--only", name))
    flags = {"fresh": [], "cached": ["--cache-dir", app.parent / "cache"]}
    order = ("fresh", "cached") if first == "fresh" else ("cached", "fresh")
    results = {mode: timed(app, *args, *flags[mode]) for mode in order}
    fresh = decode(results["fresh"][0])
    cached = decode(results["cached"][0])
    cache = cached["report"].pop("cache", None)
    require(cached, fresh, f"{step.name} cached vs fresh")
    return fresh, cache, results["fresh"][1], results["cached"][1]


def validate(history, step, files, lock, record):
    require(record["focused"], outcome(step, files), step.name)
    history.verify(step, lock, record["cache"])
    extra = None
    if step.name == "cold" or step.guard:
        extra = outcome(step, files, full=True)
    elif step.stage == "check":
        extra = dict(exit=2, report=dict(schema="oil.check.v1", ok=False, diagnostics=errors(files)))
    require(record["control"], extra, f"{step.name} control")
    require(record["only"], list(step.only), step.name)
    require(record["lock_sha256"], sha(lock), step.name)
    require(record["snapshot_sha256"], sha(make_lock(files)), step.name)


def replay(trace, rng, data):
    with tempfile.TemporaryDirectory(prefix="oil-incremental-") as tmp:
        app = Path(tmp) / "project"
        start = time.perf_counter_ns()
        shutil.copytree(PROJECT, app)
        data["copy_ns"].append(time.perf_counter_ns() - start)
        history = History()
        for step, files, lock, refresh in trace:
            edit, relock = apply_edits(app, step, files, lock, refresh)
            first = rng.choice(("fresh", "cached"))
            focused, cache, fresh, cached = pair(app, step, first)
            extra, auxiliary = control(app, step)
            record = dict(only=list(step.only), lock_sha256=sha(lock), snapshot_sha256=sha(make_lock(files)),
                          focused=focused, cache=cache, control=extra)
            validate(history, step, files, lock, record)
            if step.stage == "check" and (app.parent / "cache/oproject-v1" / cache["key"]).exists():
                raise ValueError(f"{step.name}: rejected check was published")
            row = data["steps"].setdefault(step.name, dict(observation=record, samples=[]))
            require(record, row["observation"], f"{step.name} across rounds")
            row["samples"].append([first, edit, relock, fresh, cached, auxiliary])


def inputs():
    boot = ROOT / "bootstrap"
    paths = [SEED, DRIVER, DRIVER.with_name("cache.sh"), boot / "tools/opack/build.sh",
             boot / "lib/ascii.oil", boot / "targets/macos/sha256.oil"]
    for group, names in [
        ("tools/opack", "manifest order imports main"),
        ("tools/oproject", "baseline suite"),
        ("tools/oindex", "scan declarations buffer"),
        ("lib/json", "strings parse navigation values"),
    ]:
        paths.extend(boot / group / f"{name}.oil" for name in names.split())
    paths.extend(PROJECT / path for path in (cases.PACK, "Oil.lock", *cases.SOURCES))
    paths.extend(HERE / name for name in ("run.py", "cases.py", "oracle.py"))
    return {str(path.relative_to(ROOT)): sha(path.read_bytes()) for path in sorted(paths)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, default=12)
    parser.add_argument("--runs", type=int, default=11)
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("requires Linux x64")
    if args.runs < 1 or args.core not in os.sched_getaffinity(0):
        parser.error("expected positive runs and an available logical CPU")
    os.sched_setaffinity(0, {args.core})
    os.environ.update(LC_ALL="C", TZ="UTC", TMPDIR=tempfile.gettempdir())
    rng = random.Random(SHUFFLE)
    cpu = next(s.split(": ", 1)[1] for s in Path("/proc/cpuinfo").read_text().splitlines()
               if s.startswith("model name"))
    meta = dict(core=args.core, runs=args.runs, warmups=WARMUPS, shuffle=SHUFFLE,
                cpu=cpu, platform=platform.platform(), python=platform.python_version(),
                tmpdir=tempfile.gettempdir(), inputs=inputs(), load_start=os.getloadavg(),
                bash=subprocess.check_output(["bash", "--version"], text=True).splitlines()[0],
                checkout=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
    traces = {name: list(snapshots(make())) for name, make in TRACES.items()}
    data = {name: dict(copy_ns=[], steps={}) for name in traces}
    for _ in range(WARMUPS + args.runs):
        for name, trace in traces.items():
            replay(trace, rng, data[name])
    require(inputs(), meta["inputs"], "inputs changed during replay")
    meta["load_end"] = os.getloadavg()
    report = dict(schema=SCHEMA, environment=meta, columns=COLUMNS, traces=data)
    # Keep each matched sample on one line.
    print(re.sub(r'\[\s*"(?:fresh|cached)",[0-9,\snull]+\]', lambda m: json.dumps(json.loads(m[0])),
                 json.dumps(report, indent=2)))


if __name__ == "__main__":
    main()
