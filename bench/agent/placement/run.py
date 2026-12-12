"""Repeat the Linux x64 compiler-file experiment in a new scratch directory."""

import argparse
import json
import os
import random
import shutil
import subprocess
import tempfile
from pathlib import Path
from statistics import median

from bench import selfhost
from bench.agent.recovery.run import integrated, original
from bench.agent.regression import compare
from bench.language import run as language
from bench.language.workloads import Case

HERE = Path(__file__).resolve().parent
BASE = "1462112ec78cf6fb10185046fe16157f439fb0ae"
CANDIDATE = "b1a4951444b296f18ebd6a9e76b06e5aaf37b568"
SOURCE = "1e0e2619b1093ef319f6d583dfc8a45e1d6bacad"
HISTORY = {
    "record-checks-first": "fbd08041141e7bb74dab525d7a75af609ba03f634ce2758268bcf8070d261f9f",
    "record-checks": "f38901725e8c032ae348272e420010da68799399ff3aca392445810be19b262a",
}
TARGET = "linux-x64"
JOBS = ("ofd", "ojq", "records")
ROUNDS, WARMUPS, PAIR_SEED = 61, 2, 834211
CANDIDATES, BASELINES, CONTROLS = 672, 168, 112
FILES = ("ca", "cb", "holdout2", "retested", "cs-measure", "bs-measure",
         "crossover", "crossoverreload", "reload_counters")


def history():
    reports = []
    for name, digest in HISTORY.items():
        data = (HERE.parent / "recovery" / f"{name}.json").read_bytes()
        if selfhost.sha(data) != digest:
            raise ValueError(f"unexpected recovery report {name}")
        reports.append(json.loads(data, object_pairs_hook=compare.unique_keys))
    first, repeat = reports
    for key in ("candidate", "compilers", "probes", "inputs", "outputs", "source_revision"):
        if first[key] != repeat[key]:
            raise ValueError(f"recovery reports disagree on {key}")
    if first["source_revision"] != SOURCE or first["candidate"] != CANDIDATE:
        raise ValueError("wrong recovery revisions")
    return first, repeat


def copies(prefix, size):
    return [f"{prefix}-{i:03d}" for i in range(size)]


def centers(rows):
    return {key: [median(col) for col in zip(*rows[key], strict=True)] for key in sorted(rows)}


def ordered(rows):
    medians = centers(rows)
    return sorted(medians, key=lambda key: medians[key][0])


def selected(rows):
    by_cycles = ordered(rows)
    medians = centers(rows)
    by_misses = sorted(medians, key=lambda key: medians[key][2])
    # Original upper middle rank, with ties resolved in file creation order.
    return by_cycles[0], by_cycles[len(by_cycles) // 2], by_cycles[-1], by_misses[-1]


def schedule(pairs, jobs):
    keys = [f"{i}/{job}/{TARGET}" for i in range(len(pairs)) for job in jobs]
    for row in integrated.schedule(keys, ROUNDS, PAIR_SEED):
        result = []
        for item in row:
            index, job, _, first = item.split("/")
            a, b = pairs[int(index)]
            result.append((f"{a} {b} {job}/{TARGET}", a, b, job, first))
        yield result


class Builds:
    """Use just the pinned Linux seeds and the three measured inputs."""

    def __init__(self, work):
        self.work = work
        self.saved, _ = history()
        if language.HOST != TARGET:
            raise ValueError("Linux x64 required")
        self.seeds = {}
        for revision in (BASE, CANDIDATE):
            root = work / revision
            selfhost.archive(root, revision, {original.SEED, "bootstrap/SHA256SUMS"})
            seed = root / original.SEED
            digest = original.identity(seed.read_bytes())
            manifest = (root / "bootstrap/SHA256SUMS").read_text().splitlines()
            entry = digest["sha256"] + "  " + original.SEED.removeprefix("bootstrap/")
            if digest != self.saved["compilers"][revision][TARGET] or manifest.count(entry) != 1:
                raise ValueError(f"seed mismatch for {revision}")
            seed.chmod(0o700)
            self.seeds[revision] = seed

        self.root = work / SOURCE / "bootstrap"
        paths = {"bootstrap/" + path for job in JOBS[:2] for path in original.APPS[job]}
        selfhost.archive(work / SOURCE, SOURCE, paths)
        self.cases = {"records": original.records()}
        language.prepare(work, self.cases)
        for job in JOBS[:2]:
            files = {p: (self.root / p).read_bytes() for p in original.APPS[job]}
            self.cases[job] = Case(job, files, b"")
        for job, case in self.cases.items():
            info = {"files": list(case.files), **original.identity(b"\n".join(case.files.values()))}
            if info != self.saved["inputs"][job]:
                raise ValueError(f"input mismatch for {job}")

    def invoke(self, path, job="ofd", counters=False):
        directory = self.work / "records" if job == "records" else self.root
        case = self.cases[job]
        image = directory / "image"
        if counters:
            line = subprocess.check_output([self.work / "count", path, *case.arguments(TARGET)],
                                           cwd=directory, env={}, stdin=subprocess.DEVNULL)
            value = [int(field) for field in line.split()]
            if len(value) != 5:
                raise ValueError("expected five counter values")
            data = image.read_bytes()
        else:
            value, data = language.invoke(path, directory, case, TARGET)
        image.unlink()
        if original.identity(data) != self.saved["outputs"][f"{job}/{TARGET}"]:
            raise ValueError(f"unexpected image for {job} from {path.name}")
        return value

    def duplicate(self, revision, names):
        seed = self.seeds[revision]
        expected = seed.read_bytes()
        for name in names:
            path = self.work / name
            shutil.copyfile(seed, path)
            path.chmod(0o700)
            if path.read_bytes() != expected:
                raise ValueError(f"seed copy changed for {name}")

    def reload(self, names):
        for name in names:
            with (self.work / name).open("rb") as file:
                os.fsync(file.fileno())
                os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        for name in names:
            self.invoke(self.work / name)

    def count(self, names, rounds, rng=None):
        if rng is None:
            rng = random.Random(74132)
        rows = {name: [] for name in names}
        for _ in range(rounds):
            for name in rng.sample(names, len(names)):
                rows[name].append(self.invoke(self.work / name, counters=True))
        return rows

    def screen(self, revision, names):
        rng = random.Random(164954)
        rows = {}
        for offset in range(0, len(names), 24):
            batch = names[offset:offset + 24]
            self.duplicate(revision, batch)
            rows.update(self.count(batch, 3, rng))
        keep = selected(rows)
        for name in names:
            if name not in keep:
                (self.work / name).unlink()
        return rows, keep

    def pairs(self, pairs, jobs):
        rows = {}
        for index, row in enumerate(schedule(pairs, jobs)):
            for key, a, b, job, first in row:
                order = (a, b) if first == "before" else (b, a)
                times = {name: self.invoke(self.work / name, job) for name in order}
                if index >= WARMUPS:
                    rows.setdefault(key, []).append([times[a], times[b], first])
        return rows


def collect(builds):
    data = {}
    names = copies("inst", CONTROLS)
    builds.duplicate(CANDIDATE, names)
    rng = random.Random(29531)
    for _ in range(12):
        for name in rng.sample(names, len(names)):
            builds.invoke(builds.work / name)
    data["ca"] = builds.count(names, 9)
    ranked = ordered(data["ca"])
    controls = [(ranked[i], ranked[-1-i]) for i in range(3)]
    data["holdout2"] = builds.pairs(controls, JOBS[:2])
    builds.reload(ranked[::2])
    data["cb"] = builds.count(names, 11)
    data["retested"] = builds.pairs(controls, JOBS[:2])

    data["cs-measure"], cs = builds.screen(CANDIDATE, copies("cs", CANDIDATES))
    data["bs-measure"], bs = builds.screen(BASE, copies("bs", BASELINES))
    pairs = [(bs[1], name) for name in dict.fromkeys(cs)]
    data["crossover"] = builds.pairs(pairs, JOBS)
    builds.reload(cs)
    data["crossoverreload"] = builds.pairs(pairs, JOBS)
    followup = list(dict.fromkeys([cs[3], cs[0], cs[2], cs[1], bs[1]]))
    data["reload_counters"] = builds.count(followup, 21)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for raw data")
    parser.add_argument("--core", type=int, required=True)
    args = parser.parse_args()
    if language.HOST != TARGET or args.core not in os.sched_getaffinity(0):
        parser.error("select one available Linux x64 logical CPU")
    os.sched_setaffinity(0, {args.core})
    args.output.mkdir()
    with tempfile.TemporaryDirectory(prefix="oil-placement-") as tmp:
        work = Path(tmp).resolve()
        builds = Builds(work)
        subprocess.run(["cc", "-O2", HERE / "count.c", "-o", work / "count"], check=True)
        data = collect(builds)
    sums = []
    for name in sorted(FILES):
        output = args.output / f"{name}.json"
        raw = json.dumps(data[name], allow_nan=False).encode()
        with output.open("xb") as file:
            file.write(raw)
        sums.append(f"{selfhost.sha(raw)}  {output.name}\n")
    with (args.output / "SHA256SUMS").open("x") as file:
        file.writelines(sums)


if __name__ == "__main__":
    main()
