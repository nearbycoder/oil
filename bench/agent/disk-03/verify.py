"""Audit raw PERF-2 launches offline and regenerate all interval tables."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from importlib import import_module
import json
import math
from pathlib import Path
from statistics import median

from . import fixtures, run

release = import_module("bench.agent.commands-passes.replay")
study, expect = release.study, run.expect
HERE = Path(__file__).resolve().parent
SHALLOW = "f06b0731551bd0f2de40e3554a253525f2df8eaeba99c2c30e57045fc2494339"
# Contents include every relative file name and payload in generation order.
# Pin the observed layouts independently of the collector's recipe.
TREES = {
    "shallow": (1040384, SHALLOW),
    "linked": (260096, SHALLOW),
    "deep": (1040384, "1322433c7a2c9b6c98001c01f8dc4ca70450b698e172ac9653ffca4146df8280"),
    "million": (63252, "ab1c9d8bee49d6d9dad470933a1913f1ec10b3519b82e6c29c2d0203ad1cbfca"),
}


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=study.compare.unique_keys)


def positive(n):
    return type(n) is int and n > 0


def check_header(data):
    plan = run.protocol()
    expect(data["plan"], plan, "pinned protocol")
    expect(data["affinity"], plan["affinity"], "CPU affinity")
    host = data["host"]
    if not host["platform"].startswith("Linux-") or "x86_64" not in host["platform"]:
        raise ValueError("Linux x64 host required")
    expect(host["filesystem"], "tmpfs", "executables filesystem")
    expect(host["clang"], plan["versions"]["clang"], "meter compiler")
    stages = {"stage1": "oil-linux-x64", "rebuilt": "stage1", "ordinary": "rebuilt", "odu": "rebuilt"}
    expect(sorted(data["builds"]), sorted(stages), "build stages")
    for name, compiler in stages.items():
        step = data["builds"][name]
        if name in plan["flags"]:
            args = [*plan["flags"][name], *(path for path, _ in plan["sources"])]
            image = plan["images"][name]
            count, size, tokens = 166, 112881, 23626
        else:
            args, image = ["oil.oil"], plan["stage1_and_rebuild"]
            count, size, tokens = 524, plan["compiler_source"]["bytes"], 78386
        expect(step["compiler"], compiler, "compiler for " + name)
        expect(step["args"], args, "flags and ordered sources for " + name)
        expect(step["image"], image, name + " image")
        expect(step["check"], dict(schema="oil.check.v1", ok=True, count=count, sourceBytes=size,
                                   tokens=tokens, tokenSlots=tokens + 100, imageBytes=image["bytes"],
                                   reused=0, diagnostics=[]), name + " check")
        if not positive(step["build_ns"]):
            raise ValueError("invalid build time")


def check_fixture(record, job):
    fs, shape = job["filesystem"], job["shape"]
    storage = record["storage"]
    expect(storage["filesystem"], fs, "fixture filesystem")
    if not positive(storage["available_memory"]) or not positive(storage["free_bytes"]):
        raise ValueError("invalid capacity")
    if (fs != "btrfs" or storage["free_inodes"] is not None) and not positive(storage["free_inodes"]):
        raise ValueError("invalid inode capacity")
    fixtures.budget(storage, shape)
    packages, count, depth, links = fixtures.SHAPES[shape]
    size, digest = TREES[shape]
    tree = record["tree"]
    blocks, directories = tree["file_blocks"], tree["directory_blocks"]
    if any(type(n) is not int or n < 0 for n in (blocks, directories)):
        raise ValueError("invalid stat allocation")
    if fs == "tmpfs":
        # On this Linux x64 tmpfs every nonempty file occupies one 4 KiB page.
        nonempty = 1000 if shape == "million" else packages * (count - 1) // links
        expect([blocks, directories], [nonempty * 8, 0], "tmpfs blocks")
    expect(tree, dict(entries=packages * (1 + count), directories=packages, depth=depth, links=links,
                      files=packages * count, inodes=packages * count // links, unique_bytes=size,
                      contents_sha256=digest, file_blocks=blocks, directory_blocks=directories), "fixture")
    expect(record["final"], tree, "postflight fixture")
    oracle = fixtures.oracle(tree)
    expect(record["oracle"], oracle, "stat totals")
    commands = {flag: {s: run.arguments(flag, s) for s in run.TOOLS} for flag in oracle}
    expect(record["commands"], commands, "argument arrays")
    for flight in ("preflight", "postflight"):
        expect(record[flight], {f: dict.fromkeys(run.TOOLS, [0, out, 0]) for f, out in oracle.items()}, flight)
    return oracle


def check_rounds(record, job, previous_end):
    expect(record["job"], job, "run and seed")
    oracle = check_fixture(record, job)
    schedule = run.schedule(job["seed"], list(oracle), job["rounds"])
    rows = record["samples"]
    cases = {flag: [] for flag in oracle}
    if not rows or rows[0][0] <= previous_end:
        raise ValueError("missing rounds or overlapping runs")
    for i, (row, order) in enumerate(zip(rows, schedule, strict=True)):
        stamp, load, trials = row
        following = rows[i + 1][0] if i + 1 < len(rows) else record["end_ns"]
        if not positive(stamp) or not positive(following):
            raise ValueError("invalid timestamp")
        if type(load) not in (int, float) or not math.isfinite(load) or load < 0:
            raise ValueError("invalid load")
        total = 0
        for trial, (flag, sides) in zip(trials, order, strict=True):
            expect(trial[:2], [flag, sides], "seeded trial order")
            values = dict(zip(sides, trial[2:], strict=True))
            for side, sample in values.items():
                wall, cpu, rss = sample[:3]
                if not all(map(positive, [wall, cpu, rss])) or wall % 100 or cpu % 1000:
                    raise ValueError(f"invalid meter data for {flag} {side}")
                expect(sample[3:], [0, oracle[flag], 0], f"{flag} {side} exit/stdout/stderr")
                total += wall
            if i >= run.lab.WARMUPS:
                cases[flag].append(values)
        if following - stamp < total:
            raise ValueError("impossible collection window")
    return cases


def audit(data):
    check_header(data)
    cases = {}
    end = 0
    for record, job in zip(data["runs"], run.jobs(), strict=True):
        key = (job["filesystem"], job["shape"], job["run"])
        cases[key] = check_rounds(record, job, end)
        end = record["end_ns"]
    return cases


def split(trials, peer):
    """Pair within one trial. Earlier includes Oil second with the peer third."""
    balanced = study.paired(trials, peer)  # Also checks every six-order block.
    groups = {"earlier": [], "later": [], "first": []}
    for trial in trials:
        order = list(trial)
        gap = trial["O"][0] - trial[peer][0]
        groups["earlier" if order.index("O") < order.index(peer) else "later"].append(gap)
        if order[0] == "O":
            groups["first"].append(gap)
    rows = {"balanced": balanced}
    for label, gaps in groups.items():
        if len(gaps) * (3 if label == "first" else 2) != len(trials):
            raise ValueError("unbalanced orders")
        rows[label] = dict(gap=median(gaps), interval=study.compare.interval(gaps),
                           wins=sum(d < 0 for d in gaps), ties=gaps.count(0), losses=sum(d > 0 for d in gaps))
    return rows


def comparisons(cases):
    for (fs, shape, number), commands in sorted(cases.items()):
        for flag, trials in commands.items():
            for peer in "BN":
                for group, stats in split(trials, peer).items():
                    yield fs, shape, number, flag, run.TOOLS[peer], group, stats


def bounds(interval):
    return f"[{interval[0] / 1e6:+.5f}, {interval[1] / 1e6:+.5f}]"


def stamp(ns):
    return datetime.fromtimestamp(ns / 1e9, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def markdown(data):
    cases = audit(data)
    rows = list(comparisons(cases))
    pairs = [row[-1] for row in rows if row[-2] == "balanced"]
    measured = sum(3 * len(trials) for commands in cases.values() for trials in commands.values())
    modes = sum(map(len, cases.values()))
    host = data["host"]
    yield "# PERF-2 disk launch order"
    yield ""
    yield (f"Candidate `{run.REVISION}` on Linux x64, {host['cpu']}, logical CPU 9. "
           "See [method and limits](README.md) and [raw launches](raw.json).")
    yield ""
    yield (f"{measured:,} measured launches, {modes * run.lab.WARMUPS * 3:,} warmup launches "
           f"and {modes * len(run.TOOLS) * 2:,} untimed checks matched the independent totals, "
           "exited zero and produced no diagnostics. "
           f"Oil won {sum(p['wins'] for p in pairs):,} pairs, tied {sum(p['ties'] for p in pairs):,} "
           f"and lost {sum(p['losses'] for p in pairs):,}. Counts give more weight to larger samples.")
    yield ""
    yield ("Each cell below counts individual 95% intervals. Earlier and later compare Oil with one peer. "
           "First means Oil ran before both peers and overlaps earlier. Blocks combine the two order "
           "medians within each complete set of six permutations.")
    yield ""
    yield "| Group | Peer | Oil faster | Inconclusive | Oil slower |"
    yield "|---|---|---:|---:|---:|"
    for group in ("balanced", "earlier", "later", "first", "blocks"):
        for peer in ("bdu", "du"):
            outcomes = Counter()
            for _, _, _, _, name, label, stats in rows:
                if name == peer and label == ("balanced" if group == "blocks" else group):
                    interval = stats["blocks" if group == "blocks" else "interval"]
                    outcomes[release.verdict(interval)] += 1
            yield (f"| {group} | {peer} | {outcomes['Oil faster']} | {outcomes['inconclusive']} "
                   f"| {outcomes['Oil slower']} |")
    yield ""
    yield "## Collection windows"
    yield ""
    yield ("One-minute load extrema and UTC windows include the two warmups. "
           "Each mode ran once per round with all three tools. The counts exclude warmups.")
    yield ""
    yield "| Run | Filesystem | Tree | Start UTC | End UTC | Load | Rounds | Earlier / later / first |"
    yield "|---:|---|---|---|---|---:|---:|---:|"
    for record in data["runs"]:
        job = record["job"]
        samples = record["samples"]
        loads = [row[1] for row in samples]
        n = job["rounds"]
        yield (f"| {job['run']} | {job['filesystem']} | {job['shape']} | {stamp(samples[0][0])} | "
               f"{stamp(record['end_ns'])} | {min(loads):.2f}–{max(loads):.2f} | {n} | "
               f"{n // 2} / {n // 2} / {n // 3} |")
    yield ""
    yield "## Reading the tables"
    yield ""
    yield ("Process columns show median wall ms / median CPU ms / median peak RSS KiB. "
           "The total is the numeric part of stdout. `-sk[l]` reports allocated KiB and `-sb[l]` "
           "apparent bytes. With `l` each name counts. Without it each file inode counts once.")
    yield ""
    yield ("Differences are within-round Oil minus peer wall times in ms. Negative favors Oil. "
           "Intervals are two-sided 95% sign intervals for the median, without adjustment for "
           "multiple comparisons or correlation. W / T / L counts paired Oil wins, ties and losses. "
           "A dash marks groups with no block estimate.")
    for fs, shape in run.JOBS:
        yield ""
        yield f"## {fs} · {shape}"
        yield ""
        yield "| Run | Mode | Total | odu | bdu | du |"
        yield "|---:|---|---:|---:|---:|---:|"
        for number in (1, 2):
            for flag, trials in cases[fs, shape, number].items():
                columns = []
                for side in "OBN":
                    wall, cpu, rss = (median(t[side][i] for t in trials) for i in range(3))
                    columns.append(f"{wall / 1e6:.4f} / {cpu / 1e6:.4f} / {rss:g}")
                total = trials[0]["O"][4].split()[0]
                yield f"| {number} | `{flag}` | {total} | " + " | ".join(columns) + " |"
        yield ""
        yield "| Run | Mode | Peer | Group | W / T / L | Median [95% interval] | Outcome | Block 95% interval |"
        yield "|---:|---|---|---|---:|---:|---|---:|"
        for filesystem, tree, number, flag, peer, group, stats in rows:
            if (filesystem, tree) != (fs, shape):
                continue
            interval = stats["interval"]
            blocks = bounds(stats["blocks"]) if group == "balanced" else "—"
            yield (f"| {number} | `{flag}` | {peer} | {group} | {stats['wins']} / {stats['ties']} / "
                   f"{stats['losses']} | {stats['gap'] / 1e6:+.5f} {bounds(interval)} | "
                   f"{release.verdict(interval)} | {blocks} |")


def render(path):
    return "\n".join(markdown(read(path))) + "\n"


def verify(directory=HERE):
    manifest = "".join(f"{run.sha((directory / name).read_bytes())}  {name}\n"
                       for name in ("raw.json", "results.md"))
    expect((directory / "SHA256SUMS").read_text(), manifest, "checksums")
    expect((directory / "results.md").read_text(), render(directory / "raw.json"), "interval tables")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", type=Path, metavar="RAW_JSON", help="audit a collection and print Markdown")
    args = parser.parse_args()
    try:
        if args.render:
            print(render(args.render), end="")
        else:
            verify()
            print("PERF-2 builds, fixtures, launch order, parity, timings and interval tables verified offline.")
    except (ValueError, KeyError, TypeError, IndexError, OSError) as exc:
        parser.exit(1, f"PERF-2 failed: {exc}\n")


if __name__ == "__main__":
    main()
