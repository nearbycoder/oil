"""Reconstruct local Git inputs and verify Linux compiler and program parity."""

import json
import os
import subprocess
from importlib import import_module

from bench import selfhost
from bench.language import run as language
from bootstrap.tests.targets.check_elf import check_elf
from . import cases

guard = import_module("bench.agent.guard-cost.run")
identity = cases.original.identity
REVISIONS = {"A": "bdf6d0c09b83541b7ee120097f6f5c094950bade",
             "B": "9b8bc89a8ffd1dd41a7034903a8152be176d7ee2"}
X64, ARM = guard.TARGETS
STRICT = ["--must-use", "--strict-borrows"]
CHECK = ["check", "--json", "--all", *STRICT]


def arguments(case, mode, dest=None, target=X64):
    if mode == "check":
        return [*CHECK, *case.files]
    flags = STRICT if mode == "strict" else []
    return ["build", *flags, *case.files, "-o", dest, "--target", target]


def prepare(work):
    paths = {"bootstrap/" + p for files in cases.REAL.values() for p in files}
    paths.update(["bootstrap/SHA256SUMS", *guard.SEEDS.values()])
    sources, seeds = {}, {}
    for side, rev in REVISIONS.items():
        root = work / side
        selfhost.archive(root, rev, paths)
        for path in paths - {guard.SOURCE}:
            if (root / path).read_bytes() != (work / "A" / path).read_bytes():
                raise ValueError(f"changed input at {rev}:{path}")
        sources[side] = identity((root / guard.SOURCE).read_bytes())
    manifest = (work / "A/bootstrap/SHA256SUMS").read_text().splitlines()
    for host, path in guard.SEEDS.items():
        data = (work / "A" / path).read_bytes()
        check_elf(data, host)
        seeds[host] = identity(data)
        if manifest.count(f"{selfhost.sha(data)}  seeds/oil-{host}") != 1:
            raise ValueError(f"seed mismatch for {host}")

    corpus = list(cases.inputs(work / "A/bootstrap"))
    hits = list(cases.overlaps())
    inputs = {}
    for case in [*corpus, *(c for c, _ in hits)]:
        directory = work / case.name
        for file, data in case.files.items():
            path = directory / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        argv, stdin, stdout = cases.smoke(case)
        inputs[case.name] = dict(files=[[p, identity(b)] for p, b in case.files.items()],
                                 smoke=None if case.name == "oil" else
                                 dict(argv=argv, stdin=identity(stdin), stdout=identity(stdout)))
    jobs = {f"{mode}/{c.name}": (c, mode) for mode in ("build", "check") for c in corpus
            if mode == "build" or c.name not in cases.CHANGED}
    return jobs, hits, dict(revisions=REVISIONS, sources=sources, seeds=seeds, inputs=inputs,
                            check=CHECK, build=["build", "-o", "--target", X64])


def invoke(command, cwd, data=b"", status=0, error=b""):
    result = subprocess.run(command, cwd=cwd, input=data, capture_output=True, timeout=60)
    if result.returncode != status or result.stderr != error:
        raise ValueError(f"unexpected outcome in {cwd}: {result}")
    return result.stdout


def build(command, directory, args, name, target):
    dest = directory / name
    if dest.exists():
        raise ValueError(f"output path already exists: {dest}")
    out = invoke([*command, "build", *args, "-o", name, "--target", target], directory)
    if out or not os.access(dest, os.X_OK):
        raise ValueError(f"unexpected build output for {dest}")
    image = dest.read_bytes()
    check_elf(image, target)
    return image


def stages(work, runners):
    seed = work / "A" / guard.SEEDS[X64]
    seed.chmod(0o700)
    info = {}
    for side in REVISIONS:
        directory = work / side
        report = json.loads(invoke([seed, *CHECK, guard.SOURCE], directory))
        if report["ok"] is not True or report["diagnostics"]:
            raise ValueError(f"seed check failed on {side}")
        images = {t: build([seed], directory, [guard.SOURCE], t, t) for t in guard.TARGETS}
        for host, prefix in runners.items():
            if side == "A" and images[host] != (directory / guard.SEEDS[host]).read_bytes():
                raise ValueError(f"baseline compiler differs from {host} seed")
            command = [*prefix, directory / host]
            for target in guard.TARGETS:
                image = build(command, directory, [*STRICT, guard.SOURCE], f"{host}-{target}", target)
                if image != images[target]:
                    raise ValueError(f"self-rebuild mismatch: {side}/{host}/{target}")
        info[side] = {t: identity(data) for t, data in images.items()}
    if any(info["A"][t] == info["B"][t] for t in guard.TARGETS):
        raise ValueError("expected different compiler images")
    return info


def rejection(command, directory, case, offset, host):
    message = "write overlaps borrowed slice"
    *other, file = case.files
    combined = sum(len(case.files[p]) + 1 for p in other) + offset
    out = invoke([*command, *CHECK, *case.files], directory, status=2)
    doc = json.loads(out)
    [issue] = doc["diagnostics"]
    if (doc["ok"] is not False or issue["file"] != file or issue["message"] != message
            or issue["byte"] != offset or issue["combinedByte"] != combined):
        raise ValueError(f"wrong rejection for {case.name}: {doc}")
    name = f"reject-{host}"
    err = f"{message} {combined}\n".encode()
    if (invoke([*command, *arguments(case, "strict", name, host)], directory, status=2, error=err)
            or (directory / name).exists()):
        raise ValueError(f"failed strict build left output for {case.name}")
    return doc


def preflight(work, jobs, hits):
    runners = {t: language.runner(t, X64) for t in guard.TARGETS}
    compilers = stages(work, runners)
    images, checks, rejected = {}, {}, {}
    corpus = [(c, None) for c, mode in jobs.values() if mode == "build"]
    for case, offset in corpus + hits:
        name = case.name
        if name in cases.CHANGED:
            offset = case.files[next(reversed(case.files))].index(cases.CHANGED[name])
        directory = work / name
        refs = images[name] = {}
        checks[name] = {}
        for side in REVISIONS:
            for host, prefix in runners.items():
                command = [*prefix, work / side / host]
                reject = offset is not None and side == "B"
                if reject:
                    doc = rejection(command, directory, case, offset, host)
                    if doc != rejected.setdefault(name, doc):
                        raise ValueError(f"diagnostic parity failure for {name}")
                else:
                    out = invoke([*command, *CHECK, *case.files], directory)
                    doc = json.loads(out)
                    if (doc["schema"] != "oil.check.v1" or doc["ok"] is not True or doc["diagnostics"]
                            or out != checks[name].setdefault(host, out)):
                        raise ValueError(f"strict check mismatch for {name}")
                for mode in (["build"] if reject else ["build", "strict"]):
                    for target in guard.TARGETS:
                        dest = f"{side}-{host}-{mode}-{target}"
                        flags = STRICT if mode == "strict" else []
                        data = build(command, directory, [*flags, *case.files], dest, target)
                        if target not in refs:
                            refs[target] = data
                            if name == "oil":
                                if data != (work / "A" / target).read_bytes():
                                    raise ValueError(f"wrong baseline rebuild on {target}")
                            else:
                                argv, stdin, stdout = cases.smoke(case)
                                actual = invoke([*runners[target], directory / dest, *argv], directory, stdin)
                                if actual != stdout:
                                    raise ValueError(f"{name} smoke mismatch on {target}: {actual!r}")
                        if data != refs[target]:
                            raise ValueError(f"ELF mismatch for {name}/{dest}")
                        (directory / dest).unlink()
        # The check command generates code for its host. Only imageBytes may differ.
        common = []
        for host, out in checks[name].items():
            report = json.loads(out)
            if report.pop("imageBytes") != len(refs[host]):
                raise ValueError(f"wrong check image size for {name}/{host}")
            common.append(report)
        if common[0] != common[1]:
            raise ValueError(f"check host parity failure for {name}")
    for where in ("near", "far"):
        for count in (1, cases.LOANS):
            if images[f"{where}-{count}"] != images[f"{where}-0"]:
                raise ValueError(f"loan controls changed code for {where}")
    outputs = {key: (images[c.name][X64] if mode == "build" else checks[c.name][X64])
               for key, (c, mode) in jobs.items()}
    return outputs, dict(compilers=compilers, rejections=rejected,
                         images={n: {t: identity(img) for t, img in refs.items()} for n, refs in images.items()},
                         checks={n: {t: out.decode() for t, out in docs.items()} for n, docs in checks.items()})
