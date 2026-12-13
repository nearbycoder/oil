"""Recompute the comparison directly from retained, untrimmed pairs."""
from itertools import permutations
from math import ceil
import random
from statistics import median

from bench.agent.regression.compare import interval

SIDES = ("before", "after")
SETUP = ("ready", "readyKiB", "first", "launcherKiB", "workerKiB", "largeLauncherKiB", "largeWorkerKiB",
         "ordered", "edit", "capture", "snapshot", "offlineKiB", "mapLink", "imageLink", "replace")


def columns(edit):
    cols = ["beforeParent", "afterParent", "beforePrep", "before", "afterPrep", "after", "clean"]
    return cols + (["beforeFailure", "afterFailure"] if edit == "rollback" else [])


def validate(report, jobs, rounds, warmups, seed, fingerprint):
    assert report["schema"] == "oil.build-04.v1" and report["digest"] == fingerprint(report)
    assert (report["rounds"], report["warmups"], report["seed"]) == (rounds, warmups, seed)
    assert report["columns"] == columns("body") and report["rollbackColumns"] == columns("rollback")
    size = rounds + warmups
    assert len(report["environment"]["load"]) == len(report["setup"]) == size
    assert len(report["environment"]["cpu"]) == 1
    orders = [list(order) for order in permutations((*SIDES, "clean"))]
    assert report["orders"] == orders and len(report["schedules"]) == size
    rng = random.Random(seed)
    for i, schedule in enumerate(report["schedules"]):
        expected = [["/".join(job), (i + jobs.index(job)) % len(orders)] for job in rng.sample(jobs, len(jobs))]
        assert schedule == expected

    def valid(values):
        return all(type(v) is int and 0 < v < 2**63 for v in values)

    for pair in report["setup"]:
        assert set(pair) == set(SIDES)
        for values in pair.values():
            assert set(values) == set(SETUP) and valid(values.values())
    samples = report["samplesNs"]
    assert set(samples) == {"/".join(job) for job in jobs}
    for graph, edit in jobs:
        rows = samples[f"{graph}/{edit}"]
        assert len(rows) == size and all(len(row) == len(columns(edit)) and valid(row) for row in rows)


def stats(before, after, unit=1e6):
    changes = [100 * (a - b) / b for b, a in zip(before, after, strict=True)]
    low, high = interval(changes)
    wins = sum(change < 0 for change in changes)
    return (f"{median(before)/unit:.3f} | {median(after)/unit:.3f} | {median(changes):+.1f}% "
            f"[{low:+.1f}, {high:+.1f}] | {wins}/{len(changes)}")


def summarize(report, edits):
    warm = report["warmups"]
    rounds = report["setup"][warm:]
    print("## Launch, publication and peak memory\n")
    print("| Phase | Before | After | Paired change [95%] | Lower after |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for label, keys, unit in (
        ("Start through ready (ms)", ["ready"], 1e6),
        ("First locked parent (ms)", ["first"], 1e6),
        ("Start plus first parent (ms)", ["ready", "first"], 1e6),
        ("One-shot ordered (ms)", ["ordered"], 1e6),
        ("One-shot edit with cache (ms)", ["edit"], 1e6),
        ("Capture and hash snapshot (ms)", ["capture"], 1e6),
        ("One-shot saved snapshot (ms)", ["snapshot"], 1e6),
        ("Capture plus one-shot build (ms)", ["capture", "snapshot"], 1e6),
        ("Map and image links (µs)", ["mapLink", "imageLink"], 1000),
        ("Archive replacement (µs)", ["replace"], 1000),
        ("One-shot high-water mark (MiB)", ["offlineKiB"], 1024),
        ("Launcher at ready (MiB)", ["readyKiB"], 1024),
        ("Launcher after first parent (MiB)", ["launcherKiB"], 1024),
        ("Worker after first parent (MiB)", ["workerKiB"], 1024),
        ("Launcher after large edit (MiB)", ["largeLauncherKiB"], 1024),
        ("Worker after large edit (MiB)", ["largeWorkerKiB"], 1024),
    ):
        values = [[sum(pair[side][key] for key in keys) for pair in rounds] for side in SIDES]
        print(f"| {label} | {stats(*values, unit)} |")

    print("\n## Live locked edits in milliseconds\n")
    print("| Transition | Before | After | Paired change [95%] | Lower after | Clean | After below clean |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    groups = {"Valid": edits[:11], "Rejected": edits[11:14], **{e: [e] for e in edits}, "Large body": ["body"]}
    tails = []
    for label, group in groups.items():
        graph = "large" if label == "Large body" else "small"
        rows = [row for edit in group for row in report["samplesNs"][f"{graph}/{edit}"][warm:]]
        before = [r[2] + r[3] for r in rows]
        after = [r[4] + r[5] for r in rows]
        clean = [r[6] for r in rows]
        wins = sum(a < c for a, c in zip(after, clean, strict=True))
        print(f"| {label} | {stats(before, after)} | {median(clean)/1e6:.3f} | {wins}/{len(rows)} |")
        if label in ("Valid", "Rejected", "rollback", "Large body"):
            rank = ceil(.95 * len(rows)) - 1
            tails.append((label, *(sorted(v)[rank] for v in (before, after, clean))))

    print("\n## Live edit P95 in milliseconds\n")
    print("| Transition | Before | After | Clean |")
    print("| --- | ---: | ---: | ---: |")
    for label, before, after, clean in tails:
        print(f"| {label} | {before/1e6:.3f} | {after/1e6:.3f} | {clean/1e6:.3f} |")
