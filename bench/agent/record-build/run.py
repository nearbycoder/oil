"""Repeat BUILD-1 with the released compiler, resident obuild and a live locked input."""
import argparse
from contextlib import contextmanager
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import tempfile
from time import perf_counter_ns

prior = import_module("bench.agent.build-native03.run")
fixtures = prior.fixtures
ROOT, FLAGS, TARGET, CPU = prior.ROOT, prior.FLAGS, prior.TARGET, prior.CPU
ROUNDS, WARMUP = prior.ROUNDS, prior.WARMUP
MODES = ("ordered", "snapshot", "project")
RELEASE = "a65b0962eb2ca961985f5a9b1c867e6a75eaea31"  # v0.3.0
OBUILD = "2b93580d0860ad00021dc19d7db9ed1ffb36cae0"  # recorded launcher and worker sources
SEED = "9d170bb3cf6ca7c0ce54491c93477d49f28b9bd3886fb7f5c93c371fd31a3362"


def tools(work):
    # Keep both sides on the very same compiler, even in an evolving tree.
    tree = work / "source"
    tree.mkdir()
    sources = prior.run("git", "archive", RELEASE, "bootstrap/oil.oil",
                        "bootstrap/seeds/oil-linux-x64", "bootstrap/lib/ascii.oil",
                        "bootstrap/targets/macos/sha256.oil", "bootstrap/tools/opack",
                        "bootstrap/tools/ocheck/prepare.oil")
    subprocess.run(["tar", "-xf", "-"], input=sources, cwd=tree, check=True)
    folder = Path("bootstrap/tools/obuild")
    sources = prior.run("git", "archive", OBUILD, folder)
    subprocess.run(["tar", "-xf", "-"], input=sources, cwd=tree, check=True)
    inputs = {}
    for name in ("build.sh", "obuild", "builder.oil", "shared.oil", "tokens.oil", "reuse.oil", "session.oil"):
        path = folder / name
        inputs[name] = prior.sha((tree / path).read_bytes())
    seed = tree / "bootstrap/seeds/oil-linux-x64"
    assert seed.stat().st_size == 357249 and prior.sha(seed.read_bytes()) == SEED
    source = tree / "bootstrap/oil.oil"
    prior.run(seed, "build", source, "-o", work / "oil", "--target", TARGET)
    prior.run(work / "oil", "build", source, "-o", work / "stage", "--target", TARGET)
    assert seed.read_bytes() == (work / "oil").read_bytes() == (work / "stage").read_bytes()
    prior.run("bootstrap/tools/opack/build.sh", work / "opack", TARGET, cwd=tree)
    prior.run("bootstrap/tools/obuild/build.sh", work / "obuild", TARGET, cwd=tree)
    return dict(revision=RELEASE, target=TARGET, flags=FLAGS, mapped=True, source=prior.sha(source.read_bytes()),
                inputs=inputs, fixtures=prior.sha(Path(fixtures.__file__).read_bytes()),
                sha256={name: prior.sha((work / name).read_bytes())
                        for name in ("oil", "opack", "obuild", "obuild.worker", "obuild.native")})


@contextmanager
def session(work, chain):
    start = perf_counter_ns()
    with subprocess.Popen([work / "obuild", "serve", "--opack", work / "opack", *FLAGS, "--target", TARGET],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
        ready = json.loads(worker.stdout.readline())
        elapsed = perf_counter_ns() - start
        assert ready == dict(schema="oil.obuild.ready.v1", target=TARGET, flags=FLAGS,
                             compiler=chain["sha256"]["obuild.worker"])
        yield worker, elapsed
        worker.stdin.close()
        assert worker.stdout.read() == b"" and worker.wait(timeout=10) == 0


def inputs(case):
    return dict(project=str(case.project), lockSha256=prior.sha((case.project / "Oil.lock").read_bytes()))


def project_pair(worker, cases, name, edit, first_side, folder):
    parent = cases[name, "base"]
    case = cases[name, edit]
    times = {}
    def request(which, item, prepared, cold=False):
        elapsed, reply = prior.request(worker, item, folder / which, prepared, cold)
        times[which] = elapsed
        assert not cold or not reply["reusedOrder"]
        return reply

    def check(which, item, reply):
        item.check(folder / which, reply["status"], reply["stderr"].encode())

    base = request("parent", parent, inputs(parent), True)
    check("parent", parent, base)
    if edit == "rollback":
        failed = cases[name, "failed"]
        rejected = request("failure", failed, inputs(failed))
        assert rejected["parent"] == base["key"]
        check("failure", failed, rejected)
    for side in (["first", "clean"] if first_side else ["clean", "first"]):
        if side == "first":
            start = perf_counter_ns()
            prepared = inputs(case)
            times["prepare"] = perf_counter_ns() - start
            first = request(side, case, prepared)
        else:
            times[side], status, stderr = prior.direct(case.work, case.project, case.paths, folder / side)
    assert prepared["lockSha256"] == case.evidence["lock"]
    case.check(folder / "clean", status, stderr)
    check("first", case, first)
    miss = edit in ("dependency", "delete")
    assert first["parent"] == (None if miss else base["key"])
    assert first["reusedOrder"] == (not miss)
    if not case.status and not miss and name == "large":
        assert first["reused"] >= 4080
        if edit != "rollback":
            assert first["reusedTokens"] > 0
    repeat = request("repeat", case, prepared)
    cold = request("cold", case, prepared, True)
    assert repeat["parent"] == (base["key"] if case.status else first["key"])
    for which, reply in (("repeat", repeat), ("cold", cold)):
        assert first["key"] == reply["key"]
        check(which, case, reply)
    proof = dict(parent=first["parent"], key=first["key"], first=first.get("reused"),
                 repeat=repeat.get("reused"), cold=cold.get("reused"),
                 order=first["reusedOrder"], tokens=first.get("reusedTokens"), typed=first.get("reusedTyped"))
    return [times[c] for c in prior.COLUMNS + (["failure"] if edit == "rollback" else [])], proof


def schedule():
    rng = random.Random(1203)
    jobs = [(mode, name, edit) for mode in MODES for name in fixtures.PROJECTS for edit in prior.EDITS]
    for i in range(ROUNDS + WARMUP):
        if not i % 2:
            order = {j: bool(rng.getrandbits(1)) for j in jobs}
        yield [(*job, order[job] ^ bool(i % 2)) for job in rng.sample(jobs, len(jobs))]


def summaries(samples):
    result = {}
    groups = {**prior.GROUPS, **{e: [e] for e in prior.EDITS}}
    for mode in MODES:
        for name in fixtures.PROJECTS:
            prefix = f"{mode}/{name}"
            result[prefix] = {group: prior.summarize([row for e in edits
                                                      for row in samples[prefix + "/" + e][WARMUP:]])
                              for group, edits in groups.items()}
    return result


def study(work, collect):
    chain = tools(work)
    frozen = json.loads((Path(fixtures.__file__).parent / "v0.2.0.json").read_bytes())["projects"]
    cases = {(n, e): prior.Case(work, n, e, frozen[n][e]) for n in fixtures.PROJECTS for e in fixtures.EDITS}
    evidence = {f"{n}/{e}": case.evidence for (n, e), case in cases.items()}
    samples, proofs, startups, load = {}, {}, [], []
    for i, jobs in enumerate(schedule()):
        if not i % 6:
            load.append(os.getloadavg()[0])
        with session(work, chain) as (worker, elapsed):
            startups.append(elapsed)
            for mode, name, edit, first_side in jobs:
                key = f"{mode}/{name}/{edit}"
                with tempfile.TemporaryDirectory(dir=work) as folder:
                    if mode == "project":
                        row, proof = project_pair(worker, cases, name, edit, first_side, Path(folder))
                    else:
                        method = "locked" if mode == "snapshot" else mode
                        row, proof = prior.pair(worker, cases, method, name, edit, first_side, Path(folder))
                assert proofs.setdefault(key, proof) == proof
                samples.setdefault(key, []).append(row)
        if not collect:
            break
        print(f"round {i + 1}/{ROUNDS + WARMUP}", flush=True)
    result = dict(toolchain=chain, evidence=evidence, reuse=proofs)
    if collect:
        host = dict(cpu=CPU, python=platform.python_version(), kernel=platform.release(),
                    model=next(l.split(": ", 1)[1] for l in Path("/proc/cpuinfo").read_text().splitlines()
                               if l.startswith("model name")), load=load + [os.getloadavg()[0]],
                    filesystem=prior.run("stat", "-f", "-c", "%T", work).decode().strip())
        result.update(schema="oil.record-build.v1", environment=host, rounds=ROUNDS, warmups=WARMUP,
                      columns=prior.COLUMNS, samplesNs=samples, startupNs=startups, summary=summaries(samples))
        result["digest"] = prior.fingerprint(result)
    return result


def verify(report):
    assert report["schema"] == "oil.record-build.v1" and report["digest"] == prior.fingerprint(report)
    assert (report["rounds"], report["warmups"], report["columns"]) == (ROUNDS, WARMUP, prior.COLUMNS)
    assert report["environment"]["cpu"] == CPU
    assert set(report["samplesNs"]) == set(report["reuse"])
    for key, rows in report["samplesNs"].items():
        assert len(rows) == ROUNDS + WARMUP
        for row in rows:
            assert len(row) == len(prior.COLUMNS) + key.endswith("/rollback")
            assert all(type(n) is int and n > 0 for n in row)
    assert len(report["startupNs"]) == ROUNDS + WARMUP and all(
        type(n) is int and n > 0 for n in report["startupNs"])
    assert report["summary"] == summaries(report["samplesNs"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", type=Path)
    mode.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if not __debug__ or platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("use Linux x64 and Python without -O")
    if args.collect:
        os.sched_setaffinity(0, {CPU})
        assert os.sched_getaffinity(0) == {CPU}
    else:
        saved = json.loads(args.verify.read_bytes())
        verify(saved)
    with tempfile.TemporaryDirectory() as tmp:
        result = study(Path(tmp), args.collect is not None)
    if args.collect:
        verify(result)
        with args.collect.open("x") as f:
            json.dump(result, f, sort_keys=True, separators=(",", ":"))
            f.write("\n")
    else:
        for key, value in result.items():
            assert saved[key] == value, key
        print("Verified 96 transitions, images, maps, diagnostics and paired summaries.")


if __name__ == "__main__":
    main()
