"""Measure complete oagent rename invocations or replay a saved comparison."""

import argparse
import itertools
import json
import os
from pathlib import Path
import platform
import random
from statistics import median
import subprocess
import tempfile
import time

from bench.agent.regression.compare import interval, unique_keys
from bench.selfhost import sha
from . import checks

CPU = 15
BLOCKS = 4
WARMUPS = 2
SEED = 420215
JOBS = ("warm/edit", "cold/edit", "warm/conflict", "cold/conflict")
SIDES = tuple(checks.REVISIONS)


def digest(value):
    return sha(json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode())


def schedule():
    # Each of the 24 permutations occurs twice per block. Flip every
    # pair's leader on its second occurrence, then shuffle all 48 rounds.
    rng = random.Random(SEED)
    blocks = []
    for _ in range(BLOCKS):
        block = []
        for order in itertools.permutations(JOBS):
            leaders = [rng.randrange(2) for _ in order]
            for flip in (0, 1):
                block.append([(job, lead ^ flip) for job, lead in zip(order, leaders)])
        rng.shuffle(block)
        blocks.append(block)
    return blocks


def native_inputs(root):
    files = checks.read_tree(root)
    del files["SHA256SUMS"], files[f"seeds/oil-{checks.ARM}"]
    return files


def pages(data, size):
    return (len(data) + size - 1) // size


def populate(root, files, cold):
    # Plain writes give every invocation its own inodes, even on Btrfs.
    paths, expected = [], []
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if not name.startswith(checks.APP + "/") and not name.endswith(".oil"):
            path.chmod(0o700)
        with path.open("rb") as f:
            os.fsync(f.fileno())
            assert f.read() == data
            if cold:
                os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        paths.append(path)
        expected.append(0 if cold else pages(data, os.sysconf("SC_PAGE_SIZE")))
    counts = subprocess.check_output(["fincore", "-nrbo", "PAGES", *paths]).split()
    actual = list(map(int, counts))
    assert actual == expected, (cold, actual, expected)


def invoke(work, files, job, gold):
    phase, case = job.split("/")
    token, reports = gold
    report, patch = reports[case]
    with tempfile.TemporaryDirectory(dir=work) as folder:
        path = Path(folder)
        root, out = path / "tree", path / "out.patch"
        env = dict(os.environ, TMPDIR=folder)
        names = checks.EDIT if case == "edit" else checks.CONFLICT
        args = checks.command(root, token, names, out)
        populate(root, files, phase == "cold")
        assert os.sched_getaffinity(0) == {CPU}
        start = time.perf_counter_ns()
        proc = subprocess.run(args, cwd=path, env=env, capture_output=True)
        elapsed = time.perf_counter_ns() - start
        assert proc.returncode == (0 if patch else 2) and not proc.stderr and proc.stdout == report, proc
        if patch:
            assert out.is_file() and not out.is_symlink() and out.read_bytes() == patch
            out.unlink()
        assert list(path.iterdir()) == [root] and checks.read_tree(root) == files
        return elapsed


def environment(work):
    def first(*args):
        return subprocess.check_output(args, text=True).splitlines()[0]

    cpu = next(line.split(": ")[1] for line in Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    return dict(cpu=cpu, affinity=sorted(os.sched_getaffinity(0)), kernel=platform.release(),
                filesystem=first("stat", "-f", "-c", "%T", work), page_bytes=os.sysconf("SC_PAGE_SIZE"),
                python=platform.python_version(), bash=first("bash", "--version"),
                fincore=first("fincore", "--version"), diff=first("diff", "--version"),
                qemu=first(os.environ["QEMU_AARCH64"], "--version"), load1=[os.getloadavg()[0]])


def measure(work, files, gold, blocks):
    host = environment(work)
    samples = {job: [] for job in JOBS}
    for index, block in enumerate(blocks):
        for i, order in enumerate(block[:WARMUPS] + block):
            for job, lead in order:
                pair = [0, 0]
                for j in (lead, 1 - lead):
                    pair[j] = invoke(work, files[SIDES[j]], job, gold)
                if i >= WARMUPS:
                    samples[job].append(pair)
        host["load1"].append(os.getloadavg()[0])
        print(f"Finished block {index + 1}/{BLOCKS}", flush=True)
    return samples, host


def changes(deltas):
    return dict(median_ms=median(deltas) / 1e6, interval95_ms=[x / 1e6 for x in interval(deltas)])


def summarize(samples, blocks):
    assert samples.keys() == set(JOBS)
    stats = {}
    for job, pairs in samples.items():
        leads = [dict(row)[job] for block in blocks for row in block]
        assert len(pairs) == len(leads)
        assert all(len(pair) == 2 and all(type(t) is int and t > 0 for t in pair) for pair in pairs)
        deltas = [c - p for p, c in pairs]
        size = len(blocks[0])
        stats[job] = dict(pairs=len(pairs), medians_ms=[median(x) / 1e6 for x in zip(*pairs)],
                          slower=sum(x > 0 for x in deltas), ties=deltas.count(0), **changes(deltas),
                          first={side: changes([d for d, lead in zip(deltas, leads) if lead == i])
                                 for i, side in enumerate(SIDES)},
                          blocks=[changes(deltas[i:i + size]) for i in range(0, len(deltas), size)])
    return stats


def save(path, data):
    # Keep the audit readable and each series of raw pairs on one line.
    header = {k: v for k, v in data.items() if k != "samples_ns"}
    with path.open("x") as out:
        out.write(json.dumps(header, indent=2, allow_nan=False)[:-2])
        out.write(',\n  "samples_ns": {\n')
        out.write(",\n".join(f"    {json.dumps(job)}: {json.dumps(pairs)}"
                             for job, pairs in data["samples_ns"].items()))
        out.write("\n  }\n}\n")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", type=Path)
    mode.add_argument("--verify", type=Path)
    args = cli.parse_args()
    if not __debug__ or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        cli.error("requires Linux x64 with Python assertions enabled")
    if not os.path.isabs(os.environ.get("QEMU_AARCH64", "")):
        cli.error("set QEMU_AARCH64 to the absolute path of qemu-aarch64")
    if args.collect:
        if args.collect.exists():
            cli.error("choose a new output file")
        os.sched_setaffinity(0, {CPU})
    else:
        saved = json.loads(args.verify.read_bytes(), object_pairs_hook=unique_keys)
    blocks = schedule()
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        roots, inputs = checks.prepare(work)
        gold, audit = checks.audit(work, roots)
        print("Verified locked edits and refusals on x64 and QEMU ARM64", flush=True)
        files = {side: native_inputs(root) for side, root in roots.items()}
        if args.collect:
            samples, host = measure(work, files, gold, blocks)
        else:
            samples, host = saved["samples_ns"], saved["environment"]
    assert host["affinity"] == [CPU] and len(host["load1"]) == BLOCKS + 1
    design = dict(blocks=BLOCKS, rounds=len(blocks[0]), warmups=WARMUPS, seed=SEED,
                  schedule_sha256=digest(blocks), pairs=SIDES, snapshot=gold[0], stdout=checks.OUTPUT.decode(),
                  rename=checks.EDIT, conflict=checks.CONFLICT, target=checks.X64,
                  pages={k: sum(pages(b, host["page_bytes"]) for b in v.values()) for k, v in files.items()})
    data = dict(schema="oil.rename-membership.v1", design=design, inputs=inputs, environment=host,
                audit=audit, samples_ns=samples, samples_sha256=digest(samples),
                summary=summarize(samples, blocks))
    if args.collect:
        save(args.collect, data)
    else:
        assert saved.keys() == data.keys()
        for key, value in data.items():
            assert digest(value) == digest(saved[key]), key
    for job, summary in data["summary"].items():
        print(job, summary)


if __name__ == "__main__":
    main()
