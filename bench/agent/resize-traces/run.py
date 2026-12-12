"""Replay ocheck frames and locked oproject edits on pinned Linux compilers."""

import argparse
import json
import os
import platform
import struct
import subprocess
import tempfile
from pathlib import Path

from bench import selfhost
from bench.agent.incremental import cases, oracle, risk, risk_cases
from bench.agent.incremental.oracle import require, sha
from bench.agent.regression import compare
from bench.language import run as language
from bootstrap.tests.targets.check_elf import check_elf

from . import traces

COMPILER = "1e15b7d97d62c6eced45703ae68a90f9b86b57bf"
CHECKER = "a04df27ed1b261c420559861f0a8b9688fd8cc60"
STOCK = "bootstrap/examples/project"
DRIVER = "bootstrap/tools/oproject/oproject"
CHECK_FILES = {"bootstrap/tools/ocheck/" + f for f in (
    "build.sh", "prepare.oil", "single.oil", "builder.oil", "reuse.oil", "oneshot.oil", "checker.oil"
)}
SAVED = Path(__file__).with_name("observations.json")


def prepare(root):
    # Reuse the incremental study's file list. Its timings and tool hashes
    # play no role here. Archive every project and tool input at COMPILER.
    manifest = "bench/agent/incremental/local.json"
    selfhost.archive(root, COMPILER, {manifest})
    paths = json.loads((root / manifest).read_bytes())["environment"]["inputs"].keys()
    boot = {p for p in paths if p.startswith("bootstrap/")}
    boot.update({"bootstrap/oil.oil", "bootstrap/SHA256SUMS", "bootstrap/seeds/oil-linux-arm64"})
    helpers = {str(Path(m.__file__).relative_to(selfhost.ROOT))
               for m in (cases, oracle, risk, risk_cases, risk.run)}
    selfhost.archive(root, COMPILER, boot | helpers)
    selfhost.archive(root, CHECKER, CHECK_FILES)
    hashes = {p: sha((root / p).read_bytes()) for p in sorted(boot | helpers | CHECK_FILES)}
    for path in helpers:
        require(sha((selfhost.ROOT / path).read_bytes()), hashes[path], path)
    for script in (DRIVER, "bootstrap/tools/opack/build.sh"):
        (root / script).chmod(0o700)
    checks = (root / "bootstrap/SHA256SUMS").read_text().splitlines()
    seeds = {}
    for target in compare.TARGETS:
        path = f"bootstrap/seeds/oil-{target}"
        require(checks.count(f"{hashes[path]}  seeds/oil-{target}"), 1, path)
        seeds[target] = root / path
        seeds[target].chmod(0o700)
        check_elf(seeds[target].read_bytes(), target)
    return seeds, dict(compiler=COMPILER, checker=CHECKER, files=hashes)


def command(directory, *args, data=b"", status=0, env=None):
    proc = subprocess.run(args, cwd=directory, input=data, capture_output=True, timeout=30, env=env)
    if proc.returncode != status or proc.stderr:
        raise ValueError(f"{args} exited {proc.returncode}: {proc.stderr!r} {proc.stdout[:300]!r}")
    return proc.stdout


def build(root, seeds, runners):
    executables = {}
    for target in compare.TARGETS:
        image = root / f"ocheck-{target}"
        for host, seed in seeds.items():
            env = {**os.environ, "OIL_SEED": str(seed), "OIL_RUNNER": next(iter(runners[host]), "")}
            path = root / f"cross-{target}" if host == "linux-arm64" else image
            output = command(root, "bash", "bootstrap/tools/ocheck/build.sh", path, target, env=env)
            require(output.decode(), "", target)
        check_elf(image.read_bytes(), target)
        if (root / f"cross-{target}").read_bytes() != image.read_bytes():
            raise ValueError(f"{target}: the two seeds produced different checkers")
        executables[target] = image
    return executables


def snapshots(stock, steps):
    # Use the archived stock tree instead of the checkout used by oracle.snapshots.
    files = {p: (stock / p).read_bytes() for p in (cases.PACK, *cases.SOURCES)}
    if oracle.make_lock(files) != (stock / "Oil.lock").read_bytes():
        raise ValueError("stock lock mismatch")
    for step in steps:
        files = files.copy()
        for path, old, new in step.edits:
            require(files[path].count(old.encode()), 1, f"{step.name} edit in {path}")
            files[path] = files[path].replace(old.encode(), new.encode())
        yield step, files, oracle.make_lock(files)


def check_project_sources(app, step, files, seeds, runners):
    checks = {}
    size = len(b"\n".join(files[path] for path in cases.SOURCES))
    for target, seed in seeds.items():
        line = command(app, *runners[target], seed, "check", "--json", *cases.SOURCES,
                       status=2 if step.error else 0)
        doc = json.loads(line, object_pairs_hook=compare.unique_keys)
        require(doc["ok"], not step.error, step.name)
        require(doc["diagnostics"], [risk.diagnostic(step, files)] if step.error else [], step.name)
        if not step.error:
            require((doc["sourceBytes"], doc["reused"]), (size, 0), step.name)
        checks[target] = doc
    return size, checks


def arm_build(app, driver, step, checks, runner, hit):
    # oproject always checks with the host compiler, even for a cross-build.
    for path in ("fresh", "cached"):
        (app / path).unlink(missing_ok=True)
    result, cache = risk.pair(app, driver, "build", "--target", "linux-arm64")
    require(cache["hit"], hit, f"{step.name} ARM64 cache")
    require(result["exit"], 2 if step.error else 0, step.name)
    report = result["report"]
    require(report["target"], "linux-arm64", step.name)
    require(report["checkTarget"], "linux-x64", step.name)
    require(report["stage"], "check" if step.error else "build", step.name)
    require(report["ok"], not step.error, step.name)
    require(report["check"], checks["linux-x64"], step.name)
    if step.error:
        if any((app / path).exists() for path in ("fresh", "cached")):
            raise ValueError(f"{step.name}: published rejected ARM64 image")
        return None
    image = (app / "fresh").read_bytes()
    if image != (app / "cached").read_bytes():
        raise ValueError(f"{step.name}: different ARM64 images")
    check_elf(image, "linux-arm64")
    require(len(image), checks["linux-arm64"]["imageBytes"], step.name)
    require(report["artifact"], dict(bytes=len(image), sha256=sha(image)), step.name)
    require(command(app, *runner, "./fresh").decode(), step.output, step.name)
    return sha(image)


def project(root, seeds, runners, name, steps):
    driver = root / DRIVER
    baseline = root / name / "baseline.json"
    history = oracle.History()
    seen = {}
    rows = []
    for step, files, lock in snapshots(root / STOCK, steps):
        app = root / name / step.name
        risk.snapshot(app, driver, files, lock)
        size, checks = check_project_sources(app, step, files, seeds, runners)
        hits, native, stdout = risk.check_build(app, seeds["linux-x64"], driver, step, files, lock, seen)
        if not step.error:
            image = (app / "fresh").read_bytes()
            check_elf(image, "linux-x64")
            require(len(image), checks["linux-x64"]["imageBytes"], step.name)
        arm = arm_build(app, driver, step, checks, runners["linux-arm64"], hits["build"])
        focused, cache = risk.pair(app, driver, "test", *risk.selection(step.only))
        require(focused, risk.expected_test(step, files), f"{step.name} focused")
        history.verify(step, lock, cache)
        hits.update(test=cache and cache["hit"], runner=cache and cache.get("runner", {}).get("hit"))
        guard = None
        if step.name == "cold" or step.guard:
            issue, guard = risk.full_suite(app, driver, step, files, baseline)
            require(issue, checks["linux-x64"]["diagnostics"][0] if step.error else None, step.name)
        report = focused["report"]
        rows.append(dict(step=step.name, lock=sha(lock), sourceBytes=size, checks=checks,
                         images={"linux-x64": native, "linux-arm64": arm}, stdout=stdout,
                         only=step.only, stage=report["stage"], tests=report.get("suite", {}).get("tests"),
                         message=report.get("message"), cache=hits, full=guard))
    return rows


def issue(frame):
    token, code, message = frame.error
    require(frame.data.count(token.encode()), 1, frame.name)
    site = oracle.position({cases.APP: frame.data}, cases.APP, token)
    return dict(code=code, message=message, file=cases.APP, byte=site["byte"],
                combinedByte=site["byte"], line=site["line"], column=site["column"])


def fresh(folder, frame, seed, runner):
    if frame.data.startswith(b"use "):
        # The stream checker cannot open imports. The project trace separately
        # checks these bytes with their real vendor and sibling dependencies.
        doc = dict(schema="oil.check.v1", ok=False, diagnostics=[issue(frame)])
        return (json.dumps(doc, separators=(",", ":")) + "\n").encode()
    (folder / cases.APP).write_bytes(frame.data)
    line = command(folder, *runner, seed, "check", "--json", cases.APP, status=2 if frame.error else 0)
    doc = json.loads(line, object_pairs_hook=compare.unique_keys)
    require(doc["schema"], "oil.check.v1", frame.name)
    require(doc["ok"], not frame.error, frame.name)
    require(doc["diagnostics"], [issue(frame)] if frame.error else [], frame.name)
    if not frame.error:
        require((doc["sourceBytes"], doc["count"], doc["reused"]), (len(frame.data), 5, 0), frame.name)
        require(command(folder, *runner, seed, "build", cases.APP, "-o", "image").decode(), "", frame.name)
        image = folder / "image"
        check_elf(image.read_bytes(), folder.name)
        require(image.stat().st_size, doc["imageBytes"], frame.name)
        image.unlink()
    return line


def verify(frame, line, reference, stats):
    if stats and frame.skipped is not None:
        require(reference.count(b'"reused":0'), 1, frame.name)
        reference = reference.replace(b'"reused":0', f'"reused":{frame.skipped}'.encode())
    if line != reference:
        raise ValueError(f"{frame.name} stats={stats}: expected {reference!r}, got {line!r}")


def stream(root, seed, exe, runner):
    folder = root / exe.name.removeprefix("ocheck-")
    (folder / "src").mkdir(parents=True)
    app = root / "imported/cold"
    frames = list(traces.frames((app / cases.APP).read_bytes()))
    references = [fresh(folder, frame, seed, runner) for frame in frames]
    data = b"".join(struct.pack("<I", len(f.data)) + f.data for f in frames)
    for stats in (False, True):
        options = ["--stats"] if stats else []
        # The label names an existing file beside a real sibling module.
        response = command(app, *runner, exe, *options, cases.APP, data=data)
        lines = response.splitlines(keepends=True)
        for frame, line, reference in zip(frames, lines, references, strict=True):
            verify(frame, line, reference, stats)
    return [dict(step=f.name, bytes=len(f.data), sha256=sha(f.data), reused=f.skipped,
                 reference="unsupported-import" if f.data.startswith(b"use ") else "seed",
                 response=line.decode()) for f, line in zip(frames, references, strict=True)]


def collect():
    if platform.system() != "Linux" or language.HOST != "linux-x64":
        raise ValueError("requires Linux x64")
    with tempfile.TemporaryDirectory(prefix="oil-resize-") as tmp:
        root = Path(tmp).resolve()
        seeds, inputs = prepare(root)
        runners = {t: language.runner(t, language.HOST) for t in seeds}
        images = build(root, seeds, runners)
        inputs["checkers"] = {t: sha(p.read_bytes()) for t, p in images.items()}
        projects = {name: project(root, seeds, runners, name, make()) for name, make in traces.PROJECTS.items()}
        streams = {t: stream(root, seeds[t], images[t], runners[t]) for t in seeds}
    return dict(schema="oil.resize-traces.v1", inputs=inputs, projects=projects, streams=streams)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="print a new report instead of checking the saved one")
    args = parser.parse_args()
    result = collect()
    if args.record:
        print(json.dumps(result, indent=2))
        return
    saved = json.loads(SAVED.read_bytes(), object_pairs_hook=compare.unique_keys)
    require(saved.keys() == result.keys(), True, "report keys")
    for group, rows in result.items():
        if isinstance(rows, dict):
            require(sorted(saved[group]), sorted(rows), group)
            for key, value in rows.items():
                require(saved[group][key], value, f"{group}/{key}")
        else:
            require(saved[group], rows, group)
    print("Matched both checker targets and all clean and cached project traces.")


if __name__ == "__main__":
    main()
