"""Replay the two frozen BUILD-1 graphs with a fresh parent for each first edit."""
import argparse
from contextlib import contextmanager
from importlib import import_module
import json
import math
import os
from pathlib import Path
import platform
import random
from statistics import median
import subprocess
import tempfile
from time import perf_counter_ns

from bench.agent.regression.compare import interval

ROOT = Path(__file__).resolve().parents[3]
fixtures = import_module("bench.agent.edit-oracle.fixtures")
sha = fixtures.sha
CPU = 12
TARGET = "linux-x64"
FLAGS = ["--must-use", "--strict-borrows"]
RELEASE = "7f8c078f3cdfca4fc3184e1ba5fbecab2998840d"
MEASURED = "874e541521531b9d1a89355324af4b69f3bd8965"
SEED = "fd403784d217ab00fcf4ed60a5c6856694eb61b95d876a1178a4286945b2bc0e"
ROUNDS = 36
WARMUP = 2
EDITS = fixtures.EDITS[1:]
GROUPS = {"valid": EDITS[:11], "transitive": EDITS[:8], "rejected": EDITS[11:14],
          "bad-test": ["bad-test"], "rollback": ["rollback"]}
MODES = ("ordered", "locked")
COLUMNS = ["parent", "prepare", "clean", "first", "repeat", "cold"]


def run(*args, cwd=ROOT):
    result = subprocess.run(args, cwd=cwd, capture_output=True, check=True, timeout=30)
    assert not result.stderr, result
    return result.stdout


def tools(work, measured):
    # Replay the archived run with the compiler it measured. Never execute
    # an arbitrary revision supplied by a recording.
    root = ROOT
    if measured:
        root = work / "measured"
        root.mkdir()
        sources = run("git", "archive", MEASURED, "bootstrap/oil.oil",
                      "bootstrap/seeds/oil-linux-x64", "bootstrap/lib/ascii.oil",
                      "bootstrap/targets/macos/sha256.oil", "bootstrap/tools/opack",
                      "bootstrap/tools/ocheck/prepare.oil", "bootstrap/tools/obuild")
        subprocess.run(["tar", "-xf", "-"], input=sources, cwd=root, check=True)
    seed = work / "seed"
    seed.write_bytes(run("git", "show", RELEASE + ":bootstrap/seeds/oil-linux-x64"))
    assert seed.stat().st_size == 313625 and sha(seed.read_bytes()) == SEED
    seed.chmod(0o700)
    source = root / "bootstrap/oil.oil"
    run(seed, "build", source, "-o", work / "oil", "--target", TARGET)
    run(work / "oil", "build", source, "-o", work / "stage", "--target", TARGET)
    assert (work / "oil").read_bytes() == (work / "stage").read_bytes() == (
        root / "bootstrap/seeds/oil-linux-x64").read_bytes()
    run("bootstrap/tools/opack/build.sh", work / "opack", TARGET, cwd=root)
    run("bootstrap/tools/obuild/build.sh", work / "obuild", TARGET, cwd=root)
    return dict(release=RELEASE, target=TARGET, flags=FLAGS, mapped=True,
                source=sha(source.read_bytes()), fixtures=sha(Path(fixtures.__file__).read_bytes()),
                sha256={name: sha((work / name).read_bytes())
                        for name in ("seed", "oil", "opack", "obuild", "obuild.worker")})


def capture(pack, project, output):
    start = perf_counter_ns()
    with output.open("xb") as file:
        subprocess.run([pack, "snapshot-locked", ".", "--manifest-digest"], cwd=project,
                       stdout=file, check=True)
    digest = sha(output.read_bytes())
    return digest, perf_counter_ns() - start


def direct(work, project, paths, output):
    command = [work / "oil", "build", *FLAGS, "--map", str(output) + ".map",
               *paths, "-o", output, "--target", TARGET]
    start = perf_counter_ns()
    result = subprocess.run(command, cwd=project, capture_output=True)
    elapsed = perf_counter_ns() - start
    assert not result.stdout
    return elapsed, result.returncode, result.stderr


class Case:
    def __init__(self, work, name, edit, frozen):
        self.work, self.name, self.edit = work, name, edit
        self.project = work / name / edit
        self.paths = fixtures.materialize(name, edit, self.project)
        assert sha((self.project / "Oil.lock").read_bytes()) == frozen["lockSha256"]
        assert fixtures.predecessor(edit) == frozen["parent"]
        manifest = sha((self.project / "Oil.pack").read_bytes())
        expected = manifest.encode() + b"  Oil.pack\n" + b"".join(
            p.encode() + b"\0" + (self.project / p).read_bytes() + b"\0" for p in self.paths) + b"\0"
        self.snapshot = self.project / ".input"
        self.digest, _ = capture(work / "opack", self.project, self.snapshot)
        assert self.snapshot.read_bytes() == expected
        self.ordered = self.read_sources()
        self.locked = dict(snapshot=str(self.snapshot), sha256=self.digest)
        self.image = self.project / ".clean"
        self.mapping = self.project / ".clean.map"
        _, self.status, self.stderr = direct(work, self.project, self.paths, self.image)
        assert self.status == frozen["buildExit"]
        self.evidence = dict(snapshot=self.digest, status=self.status, stderr=self.stderr.decode(),
                             lock=frozen["lockSha256"], testExit=frozen["testExit"])
        if self.status:
            assert self.stderr and not self.image.exists() and not self.mapping.exists()
        else:
            self.stdout = frozen["run"]["stdout"].encode()
            assert not self.stderr and run(self.image) == self.stdout
            self.evidence.update(stdout=self.stdout.decode(), image=sha(self.image.read_bytes()),
                                 map=sha(self.mapping.read_bytes()))

    def read_sources(self):
        return dict(root=str(self.project), sources=[[p, sha((self.project / p).read_bytes())]
                                                     for p in self.paths])

    def check(self, image, status, stderr):
        assert (status, stderr) == (self.status, self.stderr)
        mapping = Path(str(image) + ".map")
        if status:
            assert not image.exists() and not mapping.exists()
        else:
            assert image.read_bytes() == self.image.read_bytes()
            assert mapping.read_bytes() == self.mapping.read_bytes()
            assert run(image) == self.stdout


@contextmanager
def session(work, hashes):
    start = perf_counter_ns()
    proc = subprocess.Popen([work / "obuild", "serve", *FLAGS, "--target", TARGET],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        ready = json.loads(proc.stdout.readline())
        elapsed = perf_counter_ns() - start
        assert ready == dict(schema="oil.obuild.ready.v1", target=TARGET, flags=FLAGS,
                             compiler=hashes["obuild.worker"])
        yield proc, elapsed
    finally:
        proc.stdin.close()
        assert proc.stdout.read() == b"" and proc.wait(timeout=10) == 0
        proc.stdout.close()


def request(worker, case, image, inputs, cold=False):
    start = perf_counter_ns()
    data = dict(inputs, output=str(image),
                map=str(image) + ".map", cold=cold)
    worker.stdin.write(json.dumps(data).encode() + b"\n")
    worker.stdin.flush()
    result = json.loads(worker.stdout.readline())
    elapsed = perf_counter_ns() - start
    assert result["schema"] == "oil.obuild.session.v1" and result["status"] == case.status
    assert result["target"] == TARGET and result["flags"] == FLAGS
    assert result["ok"] == (case.status == 0)
    if not case.status:
        assert result["published"] and result["count"] >= result["eligible"] >= result["reused"]
        assert result["imageBytes"] == case.image.stat().st_size
        assert not cold or (result["parent"] is None and not result["reused"])
    return elapsed, result


def pair(worker, cases, mode, name, edit, first_side, folder):
    base = cases[name, "base"]
    case = cases[name, edit]
    times = {}
    times["parent"], parent = request(worker, base, folder / "parent", getattr(base, mode), True)
    base.check(folder / "parent", parent["status"], parent["stderr"].encode())
    if edit == "rollback":
        failed = cases[name, "failed"]
        times["failure"], bad = request(worker, failed, folder / "failure", getattr(failed, mode))
        assert bad["parent"] == parent["key"]
        failed.check(folder / "failure", bad["status"], bad["stderr"].encode())
    # Keep the comparison adjacent. No validation runs, cold build or repeat in between.
    for side in (["first", "clean"] if first_side else ["clean", "first"]):
        if side == "first":
            if mode == "locked":
                snapshot = folder / "snapshot"
                digest, times["prepare"] = capture(case.work / "opack", case.project, snapshot)
                inputs = dict(snapshot=str(snapshot), sha256=digest)
            else:
                start = perf_counter_ns()
                inputs = case.read_sources()
                times["prepare"] = perf_counter_ns() - start
            times[side], first = request(worker, case, folder / side, inputs)
        else:
            times[side], status, stderr = direct(case.work, case.project, case.paths, folder / side)
    if mode == "locked":
        assert digest == case.digest
    else:
        assert inputs == case.ordered
    case.check(folder / "clean", status, stderr)
    case.check(folder / "first", first["status"], first["stderr"].encode())
    miss = edit in ("dependency", "delete")
    assert first["parent"] == (None if miss else parent["key"])
    assert not miss or not first["reused"]
    if not case.status and not miss and name == "large":
        assert first["reused"] >= 4080
    times["repeat"], repeat = request(worker, case, folder / "repeat", inputs)
    assert repeat["parent"] == (parent["key"] if case.status else first["key"])
    times["cold"], cold = request(worker, case, folder / "cold", inputs, True)
    for side, result in (("repeat", repeat), ("cold", cold)):
        assert result["key"] == first["key"]
        case.check(folder / side, result["status"], result["stderr"].encode())
    proof = dict(parent=first["parent"], key=first["key"], first=first.get("reused"),
                 repeat=repeat.get("reused"), cold=cold.get("reused"))
    return [times[k] for k in COLUMNS + (["failure"] if edit == "rollback" else [])], proof


def schedule():
    rng = random.Random(1203)
    jobs = [(mode, name, edit) for mode in MODES for name in fixtures.PROJECTS for edit in EDITS]
    for i in range(ROUNDS + WARMUP):
        if not i % 2:
            order = {j: bool(rng.getrandbits(1)) for j in jobs}
        yield [(*job, order[job] ^ bool(i % 2)) for job in rng.sample(jobs, len(jobs))]


def summarize(rows):
    parent, prepare, clean, first, repeat, cold = zip(*(r[:6] for r in rows))
    delta = [a - b for a, b in zip(first, clean)]
    inclusive = [a + b for a, b in zip(first, prepare)]
    full_delta = [a - b for a, b in zip(inclusive, clean)]
    ratios = [b / a for a, b in zip(first, clean)]

    def bounds(data, factor=1e6):
        return [round(n / factor, 4) for n in (median(data), *interval(data))]
    return dict(n=len(rows), wins=sum(d < 0 for d in delta),
                medianMs=[round(median(column) / 1e6, 4)
                          for column in (parent, prepare, clean, first, repeat, cold)],
                firstP95Ms=round(sorted(first)[math.ceil(.95 * len(rows)) - 1] / 1e6, 4),
                deltaMs=bounds(delta), speedup=bounds(ratios, 1), withPreparationDeltaMs=bounds(full_delta),
                withPreparationWins=sum(d < 0 for d in full_delta),
                withPreparationMs=round(median(inclusive) / 1e6, 4),
                withPreparationRatio=bounds([c / a for c, a in zip(clean, inclusive)], 1))


def summaries(samples):
    result = {}
    for mode in MODES:
        for name in fixtures.PROJECTS:
            prefix = f"{mode}/{name}"
            groups = {**GROUPS, **{e: [e] for e in EDITS}}
            result[prefix] = {group: summarize([row for e in edits
                                                for row in samples[prefix + "/" + e][WARMUP:]])
                              for group, edits in groups.items()}
    return result


def verify_samples(report):
    assert report["schema"] == "oil.build-native03.v1"
    assert (report["rounds"], report["warmups"], report["columns"]) == (ROUNDS, WARMUP, COLUMNS)
    assert report["environment"]["cpu"] == CPU
    assert set(report["samplesNs"]) == {f"{m}/{n}/{e}" for m in MODES for n in fixtures.PROJECTS for e in EDITS}
    for key, rows in report["samplesNs"].items():
        assert len(rows) == ROUNDS + WARMUP
        for row in rows:
            assert len(row) == len(COLUMNS) + key.endswith("/rollback")
            assert all(type(n) is int and n > 0 for n in row)
    assert len(report["startupNs"]) == ROUNDS + WARMUP and all(
        type(n) is int and n > 0 for n in report["startupNs"])
    assert report["summary"] == summaries(report["samplesNs"])
    assert report["digest"] == fingerprint(report)


def fingerprint(report):
    return sha(json.dumps({k: v for k, v in report.items() if k != "digest"},
                          sort_keys=True, separators=(",", ":")).encode())


def study(work, collect, measured=False):
    chain = tools(work, measured)
    frozen = json.loads((Path(fixtures.__file__).parent / "v0.2.0.json").read_bytes())["projects"]
    cases = {(n, e): Case(work, n, e, frozen[n][e]) for n in fixtures.PROJECTS for e in fixtures.EDITS}
    evidence = {f"{n}/{e}": case.evidence for (n, e), case in cases.items()}
    samples, proofs, startups, load = {}, {}, [], []
    for i, jobs in enumerate(schedule()):
        if i % 6 == 0:
            load.append(os.getloadavg()[0])
        with session(work, chain["sha256"]) as (worker, elapsed):
            startups.append(elapsed)
            for mode, name, edit, first_side in jobs:
                key = f"{mode}/{name}/{edit}"
                with tempfile.TemporaryDirectory(dir=work) as folder:
                    row, proof = pair(worker, cases, mode, name, edit, first_side, Path(folder))
                assert proofs.setdefault(key, proof) == proof
                samples.setdefault(key, []).append(row)
        if not collect:
            break
        print(f"round {i+1}/{ROUNDS+WARMUP}", flush=True)
    repeated = dict(toolchain=chain, evidence=evidence, reuse=proofs)
    if not collect:
        return repeated
    host = dict(cpu=CPU, python=platform.python_version(), kernel=platform.release(),
                model=next(l.split(": ", 1)[1] for l in Path("/proc/cpuinfo").read_text().splitlines()
                           if l.startswith("model name")), load=load + [os.getloadavg()[0]],
                filesystem=run("stat", "-f", "-c", "%T", work).decode().strip())
    report = dict(schema="oil.build-native03.v1", revision=run("git", "rev-parse", "HEAD").decode().strip(),
                  environment=host, rounds=ROUNDS, warmups=WARMUP, columns=COLUMNS, samplesNs=samples,
                  startupNs=startups, summary=summaries(samples), **repeated)
    report["digest"] = fingerprint(report)
    verify_samples(report)
    return report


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
        verify_samples(saved)
    with tempfile.TemporaryDirectory() as tmp:
        result = study(Path(tmp), args.collect is not None,
                       measured=args.verify is not None and saved["revision"] == MEASURED)
    if args.collect:
        with args.collect.open("x") as f:
            json.dump(result, f, indent=1, sort_keys=True)
            f.write("\n")
    else:
        for key, value in result.items():
            assert saved[key] == value, key
        print("Rebuilt all 32 transitions in both modes and verified sample summaries, images, maps and diagnostics.")


if __name__ == "__main__":
    main()
