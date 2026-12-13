"""Compare the first locked edit in two resident workers and a fresh compiler."""
import argparse
from contextlib import ExitStack
from importlib import import_module
from itertools import permutations
import json
import os
from pathlib import Path
import platform
import random
from statistics import median
import subprocess
import tempfile
from time import perf_counter_ns
from unittest.mock import patch

study = import_module("bench.agent.record-build.run")
prior, fixtures = study.prior, study.fixtures
BASE = "2b93580d0860ad00021dc19d7db9ed1ffb36cae0"
AFTER = "6e6d045141b87f1b72b0916e65396f159c8bb750"
SEED = "eccb119654ff9b0fdedbca74c6494f4869d7ea0313e5128154639bf075767a61"
TOOLS = ("before", "after")
ORDERS = list(permutations((*TOOLS, "clean")))
WARMUPS, ROUNDS = 2, 12
COLUMNS = ["beforePrep", "before", "afterPrep", "after", "clean"]


def tools(work):
    # Only obuild varies. Build both workers against the same verified sources.
    tree = work / "source"
    tree.mkdir()
    archive = prior.run("git", "archive", BASE, "bootstrap/oil.oil",
                        "bootstrap/seeds/oil-linux-x64", "bootstrap/lib/ascii.oil",
                        "bootstrap/targets/macos/sha256.oil", "bootstrap/tools/opack",
                        "bootstrap/tools/ocheck/prepare.oil", "bootstrap/tools/obuild")
    subprocess.run(["tar", "-xf", "-"], input=archive, cwd=tree, check=True)
    seed = tree / "bootstrap/seeds/oil-linux-x64"
    assert prior.sha(seed.read_bytes()) == SEED
    prior.run(seed, "build", tree / "bootstrap/oil.oil", "-o", work / "oil", "--target", prior.TARGET)
    assert (work / "oil").read_bytes() == seed.read_bytes()
    prior.run("bootstrap/tools/opack/build.sh", work / "opack", prior.TARGET, cwd=tree)
    result = dict(revision=BASE, target=prior.TARGET, flags=prior.FLAGS, mapped=True, compiler=SEED,
                  opack=prior.sha((work / "opack").read_bytes()),
                  fixtures=prior.sha(Path(fixtures.__file__).read_bytes()))
    folder = Path("bootstrap/tools/obuild")
    names = ["build.sh", "obuild", "builder.oil", "shared.oil", "tokens.oil", "reuse.oil", "session.oil"]
    for side in TOOLS:
        dest = work / side
        dest.mkdir()
        os.link(work / "opack", dest / "opack")
        if side == "after":
            archive = prior.run("git", "archive", AFTER, folder)
            subprocess.run(["tar", "-xf", "-"], input=archive, cwd=tree, check=True)
        prior.run(folder / "build.sh", dest / "obuild", prior.TARGET, cwd=tree)
        result[side] = dict(inputs={n: prior.sha((tree / folder / n).read_bytes()) for n in names},
                            sha256={n: prior.sha((dest / n).read_bytes()) for n in ("obuild", "obuild.worker")})
    return result


def trial(workers, cases, edit, order, dest):
    case = cases[edit]
    parents, outputs, times = {}, {}, {}
    for side in order:
        if side == "clean":
            continue
        for step in (["base", "failed"] if edit == "rollback" else ["base"]):
            output = dest / (side + "-" + step)
            _, reply = prior.request(workers[side], cases[step], output,
                                     study.inputs(cases[step]), cold=step == "base")
            cases[step].check(output, reply["status"], reply["stderr"].encode())
            if step == "base":
                assert not reply["reusedOrder"]
                parents[side] = reply["key"]
            else:
                assert reply["parent"] == parents[side]

    # Time adjacent builds of unprimed edits. Compare and execute afterwards.
    for side in order:
        output = dest / side
        if side == "clean":
            times[side], status, stderr = prior.direct(case.work, case.project, case.paths, output)
        else:
            start = perf_counter_ns()
            request = study.inputs(case)
            times[side + "Prep"] = perf_counter_ns() - start
            times[side], outputs[side] = prior.request(workers[side], case, output, request)
    case.check(dest / "clean", status, stderr)
    miss = edit in ("dependency", "delete")
    proofs = []
    for side, reply in outputs.items():
        case.check(dest / side, reply["status"], reply["stderr"].encode())
        assert reply["parent"] == (None if miss else parents[side])
        assert reply["reusedOrder"] == (not miss)
        fields = ("count", "eligible", "reused", "reusedBytes", "reusedTokens", "reusedTyped", "reusedOrder")
        proofs.append({k: reply.get(k) for k in fields})
    assert proofs[0] == proofs[1]
    return [times[k] for k in COLUMNS], proofs[0]


def run(work, collect):
    chain = tools(work)
    frozen = json.loads((Path(fixtures.__file__).parent / "v0.2.0.json").read_bytes())["projects"]["small"]
    cases = {edit: prior.Case(work, "small", edit, frozen[edit]) for edit in fixtures.EDITS}
    evidence = {edit: case.evidence for edit, case in cases.items()}
    samples, proofs, load = {}, {}, []
    rng = random.Random(310)
    for i in range(ROUNDS + WARMUPS if collect else 1):
        load.append(os.getloadavg()[0])
        with ExitStack() as stack:
            workers = {side: stack.enter_context(study.session(work / side, chain[side]))[0]
                       for side in (TOOLS if i % 2 == 0 else reversed(TOOLS))}
            for edit in rng.sample(prior.EDITS, len(prior.EDITS)):
                order = ORDERS[(i + prior.EDITS.index(edit)) % len(ORDERS)]
                with tempfile.TemporaryDirectory(dir=work) as folder:
                    row, proof = trial(workers, cases, edit, order, Path(folder))
                assert proofs.setdefault(edit, proof) == proof
                samples.setdefault(edit, []).append(row)
    report = dict(toolchain=chain, evidence=evidence, reuse=proofs)
    if collect:
        host = dict(cpu=list(os.sched_getaffinity(0)), python=platform.python_version(),
                    kernel=platform.release(), load=load, filesystem=prior.run(
                        "stat", "-f", "-c", "%T", work).decode().strip(),
                    model=next(l.split(": ", 1)[1] for l in Path("/proc/cpuinfo").read_text().splitlines()
                               if l.startswith("model name")))
        report.update(schema="oil.small-edits.v1", rounds=ROUNDS, warmups=WARMUPS, environment=host,
                      columns=COLUMNS, samplesNs=samples)
        report["digest"] = prior.fingerprint(report)
    return report


def summarize(report):
    assert report["schema"] == "oil.small-edits.v1" and prior.fingerprint(report) == report["digest"]
    assert (report["columns"], report["warmups"], report["rounds"]) == (COLUMNS, WARMUPS, ROUNDS)
    samples = report["samplesNs"]
    assert set(samples) == set(prior.EDITS)
    for rows in samples.values():
        assert len(rows) == ROUNDS + WARMUPS
        assert all(len(r) == len(COLUMNS) and all(type(t) is int and t > 0 for t in r) for r in rows)
    print("| Edit | Before (ms) | After (ms) | Clean (ms) | Paired change | After wins vs before | After wins vs clean |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    groups = {"Valid": prior.EDITS[:11], "Rejected": prior.GROUPS["rejected"]}
    for label, edits in {**groups, **{e: [e] for e in prior.EDITS}}.items():
        rows = [r for e in edits for r in samples[e][WARMUPS:]]
        before = [r[0] + r[1] for r in rows]
        after = [r[2] + r[3] for r in rows]
        clean = [r[4] for r in rows]
        change = median(100 * (a - b) / b for a, b in zip(after, before))
        wins = [sum(a < b for a, b in zip(after, other)) for other in (before, clean)]
        print(f"| {label} | {median(before)/1e6:.3f} | {median(after)/1e6:.3f} | {median(clean)/1e6:.3f}"
              f" | {change:+.1f}% | {wins[0]}/{len(rows)} | {wins[1]}/{len(rows)} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--collect", type=Path)
    action.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if not __debug__ or platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("use Linux x64 and Python without -O")
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ):
        for name in ("OIL_SEED", "OIL_RUNNER", "OBUILD_RUNNER"):
            os.environ.pop(name, None)
        result = run(Path(tmp), args.collect is not None)
    if args.collect:
        with args.collect.open("x") as out:
            json.dump(result, out, separators=(",", ":"), sort_keys=True)
            out.write("\n")
    else:
        saved = json.loads(args.verify.read_bytes())
        for name, data in result.items():
            assert saved[name] == data, name
        result = saved
    summarize(result)


if __name__ == "__main__":
    main()
