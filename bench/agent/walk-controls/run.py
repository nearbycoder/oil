"""Replay the four freestanding tree walks with adjacent, balanced revision pairs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
from statistics import median
import subprocess
import tempfile
import time

from bench import run as suite, selfhost
from bench.agent.regression import compare
from bootstrap.tests.targets.check_elf import check_elf

HERE = Path(__file__).resolve().parent
PUBLICATION = "baaa98cbc68acff85568d5a155c71ad84e417c55"
REVISIONS = {
    "before": "e3054759d8b0ba52b401adb38fde8b24b86e8359",
    "after": "caa5c3639a8efce0195747da5e53b15411227d4c",
}
REPORTS = {
    "before": ("history/freestanding-recovery-3.json",
               "85885a3005ac2cd98bdb4c8025668a11f521e9965a76c2babcf06b10af54991e"),
    "after": ("freestanding.json",
              "7fb1bf22ac8c7dbd10caec99fbad8b8ed55985cd7a6fca9cd51305527bd664e5"),
}
TASKS = {"allfiles": "ofd", "find": "ofd", "usage": "odu", "apparent": "odu"}
CPU, SEED, WARMUPS, PAIRS = 9, 73547, 2, 128
ENV = {"PATH": "/usr/bin", "LC_ALL": "C", "PWD": "/lab/tree"}
COLUMNS = ["wall_ns", "cpu_ns", "peak_rss_KiB", "status"]


def identity(data):
    return {"bytes": len(data), "sha256": suite.sha(data)}


def references():
    # The reports were published *after* the corresponding source commits.
    refs = {}
    for side, (name, digest) in REPORTS.items():
        path = "bench/results/" + name
        local = suite.ROOT / path
        data = local.read_bytes() if local.is_file() else b""
        if suite.sha(data) != digest:
            data = subprocess.check_output(
                ["git", "--no-replace-objects", "show", f"{PUBLICATION}:{path}"],
                cwd=suite.ROOT, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
        if suite.sha(data) != digest:
            raise ValueError(f"wrong publication for {side}")
        study = json.loads(data)
        meta = study["environment"]
        sources = {p: [list(item) for item in meta["sources"][p].items()] for p in ("ofd", "odu")}
        binaries, tasks = {}, {}
        for name, program in TASKS.items():
            row = study["results"][name]
            oil = row["tools"]["oil"]
            if oil["command"] != [f"/lab/{program}", *suite.CASES[name][2]]:
                raise ValueError(f"{side}/{name} command mismatch")
            binary = dict(bytes=oil["executable_bytes"], sha256=oil["executable_sha256"])
            if binaries.setdefault(program, binary) != binary:
                raise ValueError(f"{side}/{program} changed across tasks")
            tasks[name] = dict(command=oil["command"], wall_ms=oil["median"][0],
                               output=dict(bytes=row["output_bytes"], sha256=row["sha256"]))
        refs[side] = dict(revision=REVISIONS[side], report=path, report_sha256=digest,
                          seed_sha256=meta["compiler_sha256"], oil_oil_sha256=meta["compiler_source_sha256"],
                          sources=sources, binaries=binaries, tasks=tasks)
    return refs


def build(work, side, ref):
    dest = work / side
    seed = "seeds/oil-linux-x64"
    inputs = {path for sources in ref["sources"].values() for path, _ in sources}
    inputs.update((seed, "SHA256SUMS", "oil.oil"))
    selfhost.archive(dest, REVISIONS[side], ["bench/run.py", "bench/meter.c",
                                             *("bootstrap/" + p for p in inputs)])
    for name in ("run.py", "meter.c"):
        if (dest / "bench" / name).read_bytes() != (suite.HERE / name).read_bytes():
            raise ValueError(f"{side} uses a different bench/{name}")
    boot = dest / "bootstrap"
    digest = suite.sha((boot / seed).read_bytes())
    manifest = [line.split() for line in (boot / "SHA256SUMS").read_text().splitlines()]
    if digest != ref["seed_sha256"] or [h for h, path in manifest if path == seed] != [digest]:
        raise ValueError(f"{side} seed mismatch")
    if suite.sha((boot / "oil.oil").read_bytes()) != ref["oil_oil_sha256"]:
        raise ValueError(f"{side} compiler source mismatch")
    (boot / seed).chmod(0o700)

    def compile_image(compiler, sources, name, target="linux-x64"):
        dest_image = dest / name
        command = [compiler, "build", *sources, "-o", dest_image]
        if target != "linux-x64":
            command.extend(["--target", target])
        subprocess.run(command, env={}, cwd=boot, check=True, timeout=60)
        data = dest_image.read_bytes()
        check_elf(data, target)
        return identity(data)

    def check(compiler, sources):
        result = json.loads(subprocess.check_output(
            [compiler, "check", "--json", *sources], cwd=boot, env={}, timeout=60))
        if not result["ok"] or result["diagnostics"]:
            raise ValueError(result)
        return result["imageBytes"]

    size = check(boot / seed, ["oil.oil"])
    if compile_image(boot / seed, ["oil.oil"], "oil") != dict(bytes=size, sha256=digest):
        raise ValueError(f"{side} compiler did not reproduce itself")
    arm = {}
    for program, sources in ref["sources"].items():
        paths = [p for p, _ in sources]
        if [[p, suite.sha((boot / p).read_bytes())] for p in paths] != sources:
            raise ValueError(f"{side}/{program} source mismatch")
        size = check(dest / "oil", paths)
        image = compile_image(dest / "oil", paths, program)
        if image != ref["binaries"][program] or image["bytes"] != size:
            raise ValueError(f"{side}/{program} differs from the published executable")
        arm[program] = compile_image(dest / "oil", paths, program + "-arm64", "linux-arm64")
    return arm


def schedule():
    rng = random.Random(SEED)
    # Shuffle each eight-round block separately to spread first positions over time.
    for start in [-WARMUPS, *range(0, PAIRS, 8)]:
        count = WARMUPS if start < 0 else 8
        orders = {task: list(REVISIONS) * (count // 2) for task in TASKS}
        for order in orders.values():
            rng.shuffle(order)
        for i in range(count):
            yield start + i, [(task, orders[task][i]) for task in rng.sample(list(TASKS), len(TASKS))]


def tree_identity(tree):
    # Content identity includes paths and file bytes, independent of enumeration order.
    digest = hashlib.sha256()
    files = sorted(p for p in tree.rglob("*") if p.is_file())
    for path in files:
        digest.update(path.relative_to(tree).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return dict(files=len(files), sha256=digest.hexdigest(), allocated=suite.allocation_oracle(tree).decode())


def jail(lab, executable):
    # Bind each executable at its published absolute name outside the meter.
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv",
           "--setenv", "PATH", ENV["PATH"], "--setenv", "LC_ALL", ENV["LC_ALL"],
           "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
           "--dev", "/dev", "--proc", "/proc", "--ro-bind", lab, "/lab",
           "--ro-bind", executable, f"/lab/{executable.name}", "--chdir", "/lab/tree"]
    for lib in ("/lib", "/lib64"):
        if Path(lib).exists():
            cmd += ["--ro-bind", lib, lib]
    return cmd


def measure(command):
    proc = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, check=True, timeout=60)
    # The unmodified meter exits nonzero on unsuccessful or signalled children.
    wall, cpu, rss = proc.stderr.split()
    return [round(float(wall) * 1e6), round(float(cpu) * 1e6), int(rss), proc.returncode]


def parity(command, task, expected, **kwargs):
    proc = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=60, **kwargs)
    data = proc.stdout
    if TASKS[task] == "ofd":
        data = b"".join(sorted(data.splitlines(keepends=True)))
    if proc.returncode or proc.stderr or data != expected:
        raise ValueError(task, command, proc.returncode, proc.stderr[:200], identity(data))
    return dict(status=proc.returncode, stderr_bytes=len(proc.stderr),
                stdout_sha256=suite.sha(proc.stdout), normalized=identity(data))


def summarize(rounds):
    summary = {}
    for task in TASKS:
        rows = [pair for row in rounds if row["round"] >= 0 for pair in row["pairs"] if pair["task"] == task]
        stats = {}
        for index, metric in enumerate(("wall", "cpu")):
            before = [pair["before"][index] for pair in rows]
            after = [pair["after"][index] for pair in rows]
            stats[metric] = compare.compare(before, after, 0)
        stats["wall_pct_by_first"] = {
            side: median(100 * (p["after"][0] - p["before"][0]) / p["before"][0]
                         for p in rows if p["first"] == side) for side in REVISIONS}
        summary[task] = stats
    return summary


def experiment(work, lab, refs, qemu, lib):
    shutil.copy(work / "meter", lab / "meter")
    for program in ("ofd", "odu"):
        (lab / program).touch()
    suite.fixtures(lab)
    tree = lab / "tree"
    fixture = tree_identity(tree)
    commands, expected = {}, {}
    for task, program in TASKS.items():
        expected[task] = (lab / f"{task}.expected").read_bytes()
        for side in REVISIONS:
            source = refs[side]["tasks"][task]
            if identity(expected[task]) != source["output"]:
                raise ValueError(f"fixture differs from {side}/{task}")
            commands[task, side] = jail(lab, work / side / program), source["command"]

    def validate():
        results = {task: {} for task in TASKS}
        for (task, side), (prefix, args) in commands.items():
            results[task][side] = parity(prefix + args, task, expected[task])
        return results

    if fixture["allocated"].encode() != expected["usage"]:
        raise ValueError("block allocation changed before measurement")
    pre = validate()
    rounds = []
    for i, order in schedule():
        row = dict(round=i, unix_ns=time.time_ns(), loadavg=os.getloadavg(), pairs=[])
        for task, first in order:
            pair = dict(task=task, first=first)
            for side in (first, "after" if first == "before" else "before"):
                prefix, args = commands[task, side]
                pair[side] = measure([*prefix, "/lab/meter", *args])
            row["pairs"].append(pair)
        rounds.append(row)
    end = dict(unix_ns=time.time_ns(), loadavg=os.getloadavg())
    post = validate()
    arm = {}
    for task, program in TASKS.items():
        arm[task] = {}
        for side in REVISIONS:
            args = refs[side]["tasks"][task]["command"][1:]
            cmd = [qemu, "-U", "LD_LIBRARY_PATH", work / side / (program + "-arm64"), *args]
            arm[task][side] = parity(cmd, task, expected[task], cwd=tree,
                                     env={**ENV, "LD_LIBRARY_PATH": lib})
    if fixture != tree_identity(tree) or pre != post or pre != arm:
        raise ValueError("tree, allocation or raw output changed")
    fs = subprocess.check_output(["stat", "-f", "-c", "%T", tree], text=True).strip()
    return dict(filesystem=fs, fixture=fixture, pre=pre, post=post, arm64=arm,
                summary=summarize(rounds), rounds=rounds, end=end)


def protocol():
    return dict(publication=PUBLICATION, revisions=references(), cpu=CPU, seed=SEED, pairs=PAIRS,
                warmups=WARMUPS, columns=COLUMNS, environment=ENV,
                harness_sha256={path.name: suite.sha(path.read_bytes()) for path in
                                [Path(__file__), suite.HERE / "meter.c", Path(compare.__file__)]},
                fixture_script_sha256=suite.sha((suite.HERE / "run.py").read_bytes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, nargs="+", required=True)
    parser.add_argument("--qemu", default="qemu-aarch64")
    parser.add_argument("--qemu-lib", default="")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64" or CPU not in os.sched_getaffinity(0):
        parser.error(f"requires Linux x64 with logical CPU {CPU} available")
    os.sched_setaffinity(0, {CPU})
    host = dict(platform=platform.platform(), affinity=sorted(os.sched_getaffinity(0)),
                cpu=next(line.split(": ", 1)[1] for line in Path("/proc/cpuinfo").read_text().splitlines()
                         if line.startswith("model name")), python=platform.python_version(),
                siblings=Path(f"/sys/devices/system/cpu/cpu{CPU}/topology/thread_siblings_list").read_text().strip())
    for name, exe in [("clang", "clang"), ("bwrap", "bwrap"), ("qemu", args.qemu)]:
        env = {**os.environ, "LD_LIBRARY_PATH": args.qemu_lib} if name == "qemu" else os.environ
        host[name] = subprocess.check_output([exe, "--version"], env=env, text=True).splitlines()[0]
    plan = protocol()
    studies = []
    with tempfile.TemporaryDirectory(prefix="walk-build-", dir=args.scratch[0].resolve()) as tmp:
        work = Path(tmp)
        arm = {side: build(work, side, ref) for side, ref in plan["revisions"].items()}
        subprocess.run(["clang", "-O2", suite.HERE / "meter.c", "-o", work / "meter"], check=True,
                       env={**os.environ, "TMPDIR": str(work)})
        host["meter"] = identity((work / "meter").read_bytes())
        for parent in args.scratch:
            with tempfile.TemporaryDirectory(prefix="walk-tree-", dir=parent.resolve()) as folder:
                studies.append(experiment(work, Path(folder), plan["revisions"], args.qemu, args.qemu_lib))
    report = dict(protocol=plan, host=host, arm64_binaries=arm, studies=studies)
    print(json.dumps(report, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
