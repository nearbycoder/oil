"""Rebuild the three Linux compilers and replay the original span corpus."""

import json
import tempfile
from importlib import import_module
from pathlib import Path

from bench import selfhost
from bootstrap.tests.targets.check_elf import check_elf

original = import_module("bench.agent.checker-spans.run")
verify = original.verify
guard = original.guard
X64, ARM = guard.TARGETS
REVISIONS = {
    "early": "bdf6d0c09b83541b7ee120097f6f5c094950bade",
    "previous": "7dd04cad7318c5789fb9fa8763a666827aab6c29",
    "current": "cf78e59aad4cabd7dea73fb8f0d0203cde5859cb",
}
ARCHIVE = "f84bf03fe681222a1ea12eeb4eb0fdf76b5da07bc56e221d272af04563e1d419"


def reference():
    data = (original.HERE / "raw.json").read_bytes()
    if selfhost.sha(data) != ARCHIVE:
        raise ValueError("original span study changed")
    return json.loads(data)


def prepare(work):
    # The original verifier expects an earlier A and a span-aware B. Run
    # that exact experiment twice, changing only the B compiler source.
    paths = {"bootstrap/" + p for files in verify.cases.REAL.values() for p in files}
    manifest = "bootstrap/SHA256SUMS"
    seeds, sources = {}, {}
    for side, revision in REVISIONS.items():
        root = work / side
        files = paths if side == "early" else {guard.SOURCE}
        selfhost.archive(root, revision, files | {manifest, *guard.SEEDS.values()})
        sources[side] = verify.identity((root / guard.SOURCE).read_bytes())
        entries = (root / manifest).read_text().splitlines()
        seeds[side] = {}
        for target, path in guard.SEEDS.items():
            data = (root / path).read_bytes()
            check_elf(data, target)
            if entries.count(f"{selfhost.sha(data)}  seeds/oil-{target}") != 1:
                raise ValueError(f"wrong seed for {side}/{target}")
            seeds[side][target] = verify.identity(data)
    if seeds["current"] != seeds["previous"]:
        raise ValueError("expected unchanged seeds across the optimization")

    cases = verify.cases
    corpus = list(cases.inputs(work / "early/bootstrap"))
    hits = list(cases.overlaps())
    inputs = {}
    for case in [*corpus, *(c for c, _ in hits)]:
        for file, data in case.files.items():
            path = work / case.name / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        argv, stdin, stdout = cases.smoke(case)
        inputs[case.name] = dict(files=[[p, verify.identity(b)] for p, b in case.files.items()],
                                 smoke=None if case.name == "oil" else
                                 dict(argv=argv, stdin=verify.identity(stdin), stdout=verify.identity(stdout)))
    if inputs != reference()["inputs"]:
        raise ValueError("workload differs from the original study")
    jobs = {f"{mode}/{c.name}": (c, mode) for mode in ("build", "check") for c in corpus
            if mode == "build" or c.name not in cases.CHANGED}
    return jobs, hits, dict(revisions=REVISIONS, sources=sources, seeds=seeds, inputs=inputs,
                            check=verify.CHECK, build=["build", "-o", "--target", X64],
                            original_sha256=ARCHIVE)


def preflight(work, jobs, hits, design):
    expected = reference()["evidence"]
    compilers = {}
    # Separate output trees give every invocation a fresh destination, even
    # for the historical compiler and the deliberately rejected builds.
    for side in ("previous", "current"):
        root = work / f"verify-{side}"
        root.mkdir()
        for slot, source in (("A", "early"), ("B", side)):
            directory = root / slot
            directory.mkdir()
            (directory / "bootstrap").symlink_to(work / source / "bootstrap")
        for name, case in design["inputs"].items():
            for file, _ in case["files"]:
                path = root / name / file
                path.parent.mkdir(parents=True, exist_ok=True)
                path.symlink_to(work / name / file)
        outputs, evidence = verify.preflight(root, jobs, hits)
        stages = evidence.pop("compilers")
        if stages["A"] != design["seeds"]["early"]:
            raise ValueError("failed to reproduce early seeds")
        compilers.update(early=stages["A"], **{side: stages["B"]})
        if any(evidence[key] != expected[key] for key in ("checks", "images", "rejections")):
            raise ValueError(f"output or rejection parity failed for {side}")
        for slot, name in (("A", "early"), ("B", side)):
            if name == "early" and side == "current":
                continue
            (work / name / X64).hardlink_to(root / slot / X64)
    for target in guard.TARGETS:
        if (compilers["previous"][target] != design["seeds"]["previous"][target]
                or compilers["current"][target] == compilers["previous"][target]):
            raise ValueError(f"unexpected compiler stage for {target}")
    return outputs, dict(compilers=compilers, **evidence)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        jobs, hits, design = prepare(work)
        _, evidence = preflight(work, jobs, hits, design)
        print(json.dumps(evidence["compilers"], indent=2))
