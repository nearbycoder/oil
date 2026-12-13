"""Pair one-shot and live obuild clients against the same Linux x64 compiler."""
import argparse
from contextlib import ExitStack, contextmanager
from importlib import import_module
from itertools import permutations
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
from time import perf_counter_ns
from unittest.mock import patch

from .report import columns, summarize, validate

study = import_module("bench.agent.record-build.run")
prior, fixtures = study.prior, study.fixtures
BASE = "6e6d045141b87f1b72b0916e65396f159c8bb750"
SEED = "3c45b8a170fbe73586cb9d4ca3149a0aac1709f2f6a37ccdfc812a511fc0ec58"
FOLDER = Path("bootstrap/tools/obuild")
# Retain the exact candidate across future edits. Only these trusted source
# objects can be loaded from Git if checkout bytes have since changed.
CANDIDATE = {
    "build.sh": "2ca78f250b2a68f8201e174a6d502ba7e809092f",
    "obuild": "b13d1cfa3852ee6d1d2660a38a9c1d246ee5edff",
    "builder.oil": "068176719131a6350bb20c673bba5050322d72d6",
    "shared.oil": "da52cc9646318d38a90759210a56347f37cf837c",
    "tokens.oil": "18439692c547248913675858d3932fecccbe6f6c",
    "reuse.oil": "047416ee286e7d87fccac49cccf55564aeb5eef5",
    "session.oil": "dfe1551359f7d450a21bfe1d30fba6de66984b64",
}
TARGET, FLAGS = "linux-x64", ["--checked"]
SIDES = ("before", "after")
ORDERS = list(permutations((*SIDES, "clean")))
WARMUPS, ROUNDS, RANDOM = 2, 24, 401
JOBS = [("small", edit) for edit in prior.EDITS] + [("large", "body")]


def tools(work):
    tree = work / "source"
    tree.mkdir()
    archive = prior.run("git", "archive", BASE, "bootstrap/oil.oil",
                        "bootstrap/seeds/oil-linux-x64", "bootstrap/SHA256SUMS",
                        "bootstrap/lib/ascii.oil", "bootstrap/targets/macos/sha256.oil",
                        "bootstrap/tools/opack", "bootstrap/tools/ocheck/prepare.oil", FOLDER)
    subprocess.run(["tar", "-xf", "-"], input=archive, cwd=tree, check=True)
    seed = tree / "bootstrap/seeds/oil-linux-x64"
    manifest = (tree / "bootstrap/SHA256SUMS").read_text().splitlines()
    assert f"{SEED}  seeds/oil-linux-x64" in manifest
    assert seed.stat().st_size == 365829 and prior.sha(seed.read_bytes()) == SEED
    source = tree / "bootstrap/oil.oil"
    for compiler, output in ((seed, "oil"), (work / "oil", "stage")):
        prior.run(compiler, "build", source, "-o", work / output, "--target", TARGET)
        assert (work / output).read_bytes() == seed.read_bytes()
    prior.run("bootstrap/tools/opack/build.sh", work / "opack", TARGET, cwd=tree)
    result = dict(revision=BASE, compiler=SEED, source=prior.sha(source.read_bytes()),
                  target=TARGET, flags=FLAGS, mapped=True, opack=prior.sha((work / "opack").read_bytes()),
                  fixtures=prior.sha(Path(fixtures.__file__).read_bytes()))
    for side in SIDES:
        dest = work / side
        dest.mkdir()
        if side == "after":
            for name, blob in CANDIDATE.items():
                path = FOLDER / name
                if path.is_file() and prior.run("git", "hash-object", path).decode().strip() == blob:
                    data = path.read_bytes()
                else:
                    data = prior.run("git", "cat-file", "blob", blob)
                (tree / path).write_bytes(data)
        prior.run(FOLDER / "build.sh", dest / "obuild", TARGET, cwd=tree)
        result[side] = dict(inputs={n: prior.sha((tree / FOLDER / n).read_bytes()) for n in CANDIDATE},
                            sha256={n: prior.sha((dest / n).read_bytes())
                                    for n in ("obuild", "obuild.native", "obuild.worker")})
    assert result["before"]["sha256"]["obuild.native"] == result["after"]["sha256"]["obuild.native"]
    return result


def high_water(pid):
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1])
    raise AssertionError("missing /proc VmHWM")


def memory(proc):
    # Sample at a reply boundary. Never add independent high-water marks.
    pid = proc.pid
    child, = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
    return high_water(pid), high_water(child)


@contextmanager
def session(work, side, chain, setup):
    command = [work / side / "obuild", "serve", "--opack", work / "opack", *FLAGS, "--target", TARGET]
    start = perf_counter_ns()
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        ready = json.loads(proc.stdout.readline())
        setup["ready"] = perf_counter_ns() - start
        setup["readyKiB"] = high_water(proc.pid)
        assert ready == dict(schema="oil.obuild.ready.v1", target=TARGET, flags=FLAGS,
                             compiler=chain[side]["sha256"]["obuild.worker"])
        yield proc
        proc.stdin.close()
        assert not proc.stdout.read() and proc.wait(timeout=30) == 0


def request(proc, case, output, cold=False):
    start = perf_counter_ns()
    inputs = study.inputs(case)
    prep = perf_counter_ns() - start
    assert inputs["lockSha256"] == case.evidence["lock"]
    elapsed, reply = prior.request(proc, case, output, inputs, cold)
    return prep, elapsed, reply


def inspect(case, output, reply):
    case.check(output, reply["status"], reply["stderr"].encode())
    fields = ("key", "parent", "count", "eligible", "reused", "reusedBytes",
              "reusedTokens", "reusedTyped", "reusedOrder", "published")
    return {field: reply.get(field) for field in fields}


def trial(workers, cases, job, order, dest):
    graph, edit = job
    base, case = cases[graph, "base"], cases[job]
    replies, parents, row = {}, {}, {}
    for side in order:
        if side == "clean":
            continue
        output = dest / (side + "-base")
        prep, elapsed, parent = request(workers[side], base, output, cold=True)
        row[side + "Parent"] = prep + elapsed
        parents[side] = inspect(base, output, parent)
        assert not parent["reusedOrder"] and not parent["reusedTokens"]
        if edit == "rollback":
            failed = cases[graph, "failed"]
            output = dest / (side + "-failed")
            prep, elapsed, rejected = request(workers[side], failed, output)
            row[side + "Failure"] = prep + elapsed
            inspect(failed, output, rejected)
            assert rejected["parent"] == parent["key"]

    # Nothing runs between the timed builds except client preparation and
    # protocol checks. Read files, compare and execute only after all three.
    for side in order:
        output = dest / side
        if side == "clean":
            row[side], status, stderr = prior.direct(case.work, case.project, case.paths, output)
        else:
            row[side + "Prep"], row[side], replies[side] = request(workers[side], case, output)
    case.check(dest / "clean", status, stderr)
    proofs = {}
    miss = edit in ("dependency", "delete")
    for side, reply in replies.items():
        assert reply["parent"] == (None if miss else parents[side]["key"])
        assert reply["reusedOrder"] == (not miss)
        if edit == "rollback":
            assert reply["key"] == reply["parent"] and not reply["reusedTokens"]
        proofs[side] = inspect(case, dest / side, reply)
    for key in proofs["before"].keys() - {"parent", "key"}:
        assert proofs["before"][key] == proofs["after"][key], (job, key)
    if graph == "large":
        assert proofs["after"]["reused"] >= 4080
    return [row[k] for k in columns(edit)], proofs


# A small fresh parent prevents the collector's RSS at fork from setting a
# false floor under Linux wait4. Only stdout from obuild reaches the caller.
MEMORY = """
import os, sys
pid = os.fork()
if not pid:
    os.execv(sys.argv[1], sys.argv[1:])
_, code, usage = os.wait4(pid, 0)
assert code == 0
print(usage.ru_maxrss, file=sys.stderr)
"""

# Instrument a separate build, never the one used for wall time or memory.
PUBLISH = """
import os, runpy, sys, time
samples = []
def measure(fn):
    def timed(src, dst):
        start = time.perf_counter_ns()
        fn(src, dst)
        samples.append(time.perf_counter_ns() - start)
    return timed
os.link, os.replace = measure(os.link), measure(os.replace)
sys.argv = sys.argv[1:]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
finally:
    print(*samples, file=sys.stderr)
"""


def offline(work, case, dest, side, kind):
    image = dest / (side + "-" + kind)
    # Edit reuses the original parent. Instrument the reverse transition
    # later so replacement really displaces an existing archive.
    cache_kind = "ordered" if kind in ("edit", "publish") else kind
    cache = dest / (side + "-" + cache_kind + "-cache")
    args = [work / side / "obuild", "build", "--cache-dir", cache, *FLAGS, "--map", str(image) + ".map"]
    values = {}
    if kind == "snapshot":
        path = dest / (side + ".input")
        digest, values["capture"] = prior.capture(work / "opack", case.project, path)
        assert digest == case.digest
        args.extend(["--snapshot", path])
    else:
        args.extend(case.paths)
    args.extend(["-o", image, "--target", TARGET])
    if kind in ("publish", "memory"):
        args = [sys.executable, "-IS", "-c", PUBLISH if kind == "publish" else MEMORY, *args]
    start = perf_counter_ns()
    proc = subprocess.run(args, cwd=case.project, capture_output=True, check=True)
    elapsed = perf_counter_ns() - start
    if kind == "publish":
        values["mapLink"], values["imageLink"], values["replace"] = map(int, proc.stderr.split())
    elif kind == "memory":
        values["offlineKiB"] = int(proc.stderr)
    else:
        assert not proc.stderr, proc.stderr
        values[kind] = elapsed
    reply = json.loads(proc.stdout)
    assert reply["ok"] and reply["cache"]["published"] and reply["flags"] == FLAGS and reply["target"] == TARGET
    assert bool(reply["reused"]) == (kind in ("edit", "publish"))
    assert reply["imageBytes"] == image.stat().st_size
    return values, image, reply


def setup_round(work, cases, chain, order, workers, setup, dest):
    proofs = {}
    for side in order:
        base = cases["small", "base"]
        image = dest / (side + "-first")
        prep, elapsed, reply = request(workers[side], base, image, cold=True)
        setup[side]["first"] = prep + elapsed
        assert reply["compiler"] == chain[side]["sha256"]["obuild.worker"] and reply["opack"] == chain["opack"]
        proofs[side] = {"first": inspect(base, image, reply)}
        setup[side]["launcherKiB"], setup[side]["workerKiB"] = memory(workers[side])
    for kind in ("ordered", "edit", "snapshot", "memory", "publish"):
        case = cases["small", "body" if kind == "edit" else "base"]
        pair = {side: offline(work, case, dest, side, kind) for side in order}
        for side, (values, image, reply) in pair.items():
            case.check(image, 0, b"")
            setup[side].update(values)
            proofs[side][kind] = reply
    return proofs


def collect_run(work, collect):
    chain = tools(work)
    frozen = json.loads((Path(fixtures.__file__).parent / "v0.2.0.json").read_bytes())["projects"]
    cases = {(graph, edit): prior.Case(work, graph, edit, frozen[graph][edit])
             for graph in fixtures.PROJECTS for edit in fixtures.EDITS
             if graph == "small" or edit in ("base", "body")}
    evidence = {f"{n}/{e}": case.evidence for (n, e), case in cases.items()}
    rng = random.Random(RANDOM)
    samples, proofs, setups, load, schedules = {}, {}, [], [], []
    for i in range(WARMUPS + ROUNDS if collect else 1):
        load.append(os.getloadavg()[0])
        order = SIDES if i % 2 == 0 else SIDES[::-1]
        setup = {side: {} for side in SIDES}
        with ExitStack() as stack:
            dest = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=work)))
            workers = {side: stack.enter_context(session(work, side, chain, setup[side])) for side in order}
            check = setup_round(work, cases, chain, order, workers, setup, dest)
            assert proofs.setdefault("setup", check) == check
            schedule = {}
            for job in rng.sample(JOBS, len(JOBS)):
                key = "/".join(job)
                schedule[key] = (i + JOBS.index(job)) % len(ORDERS)
                folder = dest / key
                folder.mkdir(parents=True)
                row, check = trial(workers, cases, job, ORDERS[schedule[key]], folder)
                assert proofs.setdefault(key, check) == check, key
                samples.setdefault(key, []).append(row)
                if job[0] == "large":
                    for side in order:
                        setup[side]["largeLauncherKiB"], setup[side]["largeWorkerKiB"] = memory(workers[side])
        setups.append(setup)
        schedules.append([[name, index] for name, index in schedule.items()])
    report = dict(toolchain=chain, evidence=evidence, proofs=proofs)
    if collect:
        host = dict(cpu=sorted(os.sched_getaffinity(0)), python=platform.python_version(),
                    kernel=platform.release(), load=load,
                    filesystem=prior.run("stat", "-f", "-c", "%T", work).decode().strip(),
                    model=next(line.split(": ", 1)[1] for line in Path("/proc/cpuinfo").read_text().splitlines()
                               if line.startswith("model name")))
        report.update(schema="oil.build-04.v1", rounds=ROUNDS, warmups=WARMUPS, seed=RANDOM,
                      environment=host, samplesNs=samples, setup=setups, schedules=schedules,
                      orders=[list(order) for order in ORDERS], columns=columns("body"),
                      rollbackColumns=columns("rollback"))
        report["digest"] = prior.fingerprint(report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--collect", type=Path)
    action.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if not __debug__ or platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("requires Linux x64 and Python without -O")
    if args.collect and len(os.sched_getaffinity(0)) != 1:
        parser.error("pin the collector to one CPU with taskset")
    # Reuse the earlier checked-output oracle with the new checks selected
    # for every direct build, parent, candidate and replay.
    with tempfile.TemporaryDirectory() as tmp, patch.object(prior, "FLAGS", FLAGS), patch.dict(os.environ):
        for name in ("OIL_SEED", "OIL_RUNNER", "OBUILD_RUNNER"):
            os.environ.pop(name, None)
        result = collect_run(Path(tmp).absolute(), args.collect is not None)
    if args.verify:
        saved = json.loads(args.verify.read_bytes())
        for name, value in result.items():
            assert saved[name] == value, name
        result = saved
    validate(result, JOBS, ROUNDS, WARMUPS, RANDOM, prior.fingerprint)
    if args.collect:
        with args.collect.open("x") as out:
            json.dump(result, out, sort_keys=True, separators=(",", ":"))
            out.write("\n")
    summarize(result, prior.EDITS)


if __name__ == "__main__":
    main()
