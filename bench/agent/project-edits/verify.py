"""Check the published project-edits archive and README without running Oil or Git."""

import argparse
import hashlib
import itertools
import json
import re
from collections import Counter
from functools import cache
from pathlib import Path
from statistics import median

from bench.agent.regression.compare import check_times, interval, unique_keys
from .run import projects, schedule

SAVED = Path(__file__).with_name("local.json")
MODULES = {"diamond": 8, "protocol": 21}
EDITS = ("constant", "private", "signature", "renamed", "bad-signature")
AUDITED = ("base", *EDITS, "bad-constant", "bad-private", "bad-test")
JOBS = [f"{name}/{edit}" for name in MODULES for edit in EDITS]
VERSIONS = ("parent", "edited")
PHASES = ("clean", "cold", "changed", "warm")
WARMUPS, ROUNDS = 2, 24

# The current checkout's compiler can differ from the one in this recording.
PARENT_DRIVER = "3e052453117b946c6cc325497cbfbe2cf7153f3f46f86a8149deffc3f80a3fa0"
STUDY = dict(
    inputs=dict(pin="8c1557bdd9204c4129cd0af3ab273b0191f54178",
                seed="4e5a7671b0a41b752f0625d13072b46081b99829634f44d1a4c894483ff7d397",
                driver=PARENT_DRIVER,
                opack="33fd53b5c355fd5aa6d4b8875ec24545efb5b08ff494461af089274171d9ee89"),
    scripts={
        "parent": {"oproject": PARENT_DRIVER,
                   "cache.sh": "c0859759db29bc5f2f69783a113fc2b331efcb5ee3bd82d4a57c8d83de2e9ac3"},
        "edited": {"oproject": "e1067c27a2e7eb8edffdec4ab488851055aeb3efbda484b352efab9f21b387a5",
                   "cache.sh": "52fbaca8efb3fa360323f364d25af1fa448b0c92ca5a57d4adf54240d899562d"},
    },
    cpu=10, warmups=WARMUPS, rounds=ROUNDS, shuffle=73547,
)
ENVIRONMENT = dict(cpu="AMD RYZEN AI MAX+ 395 w/ Radeon 8060S",
                   platform="Linux-7.2.10-1-cachyos-x86_64-with-glibc2.44",
                   python="3.14.8", filesystem="btrfs",
                   bash="GNU bash, version 5.3.20(1)-release (x86_64-pc-linux-gnu)")
SAMPLE_DIGEST = "6605cbb51cc889b68d930c28099f5f47fff2533a628b505851c40ebd8209b8f3"

# Direct x64 build evidence. The signature and test rename preserve the base image.
IMAGES = {
    "diamond": {
        "base": (18229, "f92b9dc009bdfb42b25182678811273f0eb860726decdd6744c5f657ea4f050c"),
        "constant": (18229, "9029da907f2d901093ae4dc055a4194d61563e498d7bf474df3a044e205a18b1"),
        "private": (18229, "0b54d8bc3050c232d0f2d325a1fd50e95f289a96af20cedbdeddd3f4a930e007"),
    },
    "protocol": {
        "base": (132768, "15156846309c72ef20b8413ec280546a302194c89b814d9166d93d640238dab4"),
        "constant": (132768, "b9ccc01a11a1ffa0bad2d8e8c9f8a2438dc2471365320fcd7cfb57874ecfa062"),
        "private": (132772, "78df335b19729d95d698c3023084d4eb832b9d7e1606e63dee81cfb6239045fb"),
    },
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def fields(value, expected, label):
    if not isinstance(value, dict) or value.keys() != set(expected):
        raise ValueError(f"{label}: expected fields {', '.join(expected)}")


def match(value, expected, label):
    """Keep JSON booleans, integer counts and floating-point statistics distinct."""
    if isinstance(expected, dict):
        fields(value, expected, label)
        for key, item in expected.items():
            match(value[key], item, f"{label}.{key}")
    elif isinstance(expected, list):
        if not isinstance(value, list) or len(value) != len(expected):
            raise ValueError(f"{label}: expected {len(expected)} entries")
        for i, item in enumerate(expected):
            match(value[i], item, f"{label}[{i}]")
    elif type(value) is not type(expected) or value != expected:
        raise ValueError(f"{label}: expected {expected!r}, got {value!r}")


@cache
def expected_audit():
    """Reconstruct ordered locks and outcomes from the graph fixtures in memory."""
    audit = {}
    for name, modules in MODULES.items():
        cases = audit[name] = {}
        for edit in AUDITED:
            inputs, graph, stdout = projects.project(name, edit)
            if len(graph["packages"]) != 4 or len(graph["modules"]) != modules:
                raise ValueError(f"{name}: unexpected workload")
            if edit == "renamed":
                inputs["main.oil"] = inputs["main.oil"].replace(b"fn test_api(", b"fn test_renamed(")
            lock = "".join(f"{hashlib.sha256(data).hexdigest()}  {path}\n" for path, data in inputs.items())
            case = cases[edit] = dict(lock=hashlib.sha256(lock.encode()).hexdigest())
            if edit.startswith("bad-"):
                diagnostic = projects.rejection(inputs, name, edit)
                case["check"] = dict(schema="oil.check.v1", ok=False, diagnostics=[diagnostic])
                continue
            source = b"\n".join(data for path, data in inputs.items() if path.endswith(".oil"))
            image = "base" if edit in ("signature", "renamed") else edit
            size, sha = IMAGES[name][image]
            if name == "diamond":
                tokens = 283 if edit == "signature" else 290
            else:
                tokens = 61803 if edit == "private" else 61799
            case["check"] = dict(schema="oil.check.v1", ok=True, count=len(re.findall(rb"\bfn\b", source)),
                                 sourceBytes=len(source), tokens=tokens, tokenSlots=tokens + 100,
                                 imageBytes=size, reused=0, diagnostics=[])
            case.update(image=dict(bytes=size, sha256=sha), stdout=stdout)
            if edit == "renamed":
                case["baseline"] = dict(ok=False, required=2, discovered=2,
                                        missing=[dict(name="test_api", file="main.oil")],
                                        added=[dict(name="test_renamed", file="main.oil")])
    return audit


def check_schedule(rows):
    """Check the generator's design. The archive has no observed order log."""
    if len(rows) != WARMUPS + ROUNDS:
        raise ValueError("wrong number of scheduled rounds")
    orders, leaders = Counter(), Counter()
    for i, row in enumerate(rows):
        jobs = []
        for job, pairs in itertools.groupby(row, key=lambda pair: pair[0]):
            jobs.append(job)
            phases = []
            for pos, (_, phase, versions) in enumerate(pairs):
                if sorted(versions) != sorted(VERSIONS):
                    raise ValueError(f"round {i} {job}: invalid driver pair")
                phases.append(phase)
                if i >= WARMUPS:
                    leaders[job, phase, pos, versions[0]] += 1
            if sorted(phases) != sorted(PHASES):
                raise ValueError(f"round {i} {job}: invalid phase order")
            if i >= WARMUPS:
                orders[job, tuple(phases)] += 1
        if sorted(jobs) != sorted(JOBS):
            raise ValueError(f"round {i}: invalid job order")
    if orders != Counter(itertools.product(JOBS, itertools.permutations(PHASES))):
        raise ValueError("missing phase permutations")
    slots = itertools.product(JOBS, PHASES, range(len(PHASES)), VERSIONS)
    if any(leaders[slot] != 3 for slot in slots):
        raise ValueError("unbalanced driver order")
    # Pin the seeded shuffle too, including job order and the two warmups.
    match(digest(rows), "1329ae4784e8d75017b247adb211224c527f27bf0d0aae3160f1f18a3d36c90b", "schedule")


def paired(after, before):
    delta = [a - b for a, b in zip(after, before, strict=True)]
    return dict(wins=sum(n < 0 for n in delta), ties=delta.count(0), losses=sum(n > 0 for n in delta),
                median_ms=median(delta) / 1e6, interval_95_ms=[n / 1e6 for n in interval(delta)])


def statistics(samples):
    fields(samples, JOBS, "samples_ns")
    results = {}
    for job in JOBS:
        row = samples[job]
        fields(row, VERSIONS, job)
        result = results[job] = {}
        for version in VERSIONS:
            phases = row[version]
            fields(phases, PHASES, f"{job}/{version}")
            for phase, values in phases.items():
                check_times(values, ROUNDS, f"{job}/{version}/{phase}")
            result[version] = dict(median_ms={p: median(phases[p]) / 1e6 for p in PHASES},
                                   changed_vs_clean=paired(phases["changed"], phases["clean"]))
        result["edited_vs_parent"] = {p: paired(row["edited"][p], row["parent"][p]) for p in PHASES}
    return results


def check_readme(readme, results, samples, audit):
    table = ["| Project and edit | Clean | Cold | First after change | Repeat | First paired difference |",
             "|---|---:|---:|---:|---:|---:|"]
    savings, failures, costs = [], [], []
    measured = Counter()
    wins = pairs = peak_ns = 0
    for job, row in results.items():
        parent, edited = (row[v]["median_ms"] for v in VERSIONS)
        changed = row["edited_vs_parent"]["changed"]
        wins += changed["wins"]
        pairs += sum(changed[k] for k in ("wins", "ties", "losses"))
        delta = changed["median_ms"]
        lo, hi = changed["interval_95_ms"]
        cells = [job, *(f"{parent[p]:.2f} → {edited[p]:.2f}" for p in PHASES),
                 f"{delta:.2f} [{lo:.2f}, {hi:.2f}]"]
        table.append("| " + " | ".join(cells) + " |")
        project, edit = job.split("/")
        valid = audit[project][edit]["check"]["ok"]
        for version in samples[job].values():
            for series in version.values():
                measured[valid] += len(series)
                peak_ns = max(peak_ns, max(series))
        if not valid:
            failures.append(-delta)
            continue
        savings.append(-delta)
        costs.append(row["edited"]["changed_vs_clean"]["median_ms"])
        lo, hi = row["edited_vs_parent"]["cold"]["interval_95_ms"]
        if not lo <= 0 <= hi:
            raise ValueError(f"{job}: cold interval excludes zero")
        warm_gap = edited["warm"] - edited["clean"]
        if warm_gap == 0 or (warm_gap < 0) != (project == "protocol"):
            raise ValueError(f"{job}: inconsistent warm result")
    match([line for line in readme.splitlines() if line.startswith("|")], table, "README timing table")

    checks = Counter(case["check"]["ok"] for cases in audit.values() for case in cases.values())
    cold = [results["diamond/private"][v]["median_ms"]["cold"] for v in VERSIONS]
    prose = " ".join(readme.split())
    for claim in (
        f"**{wins} of {pairs}** paired first cached builds",
        f"For the {len(savings)} valid cases the paired median savings ranged "
        f"from **{min(savings):.2f} to {max(savings):.2f} ms**",
        f"The {len(failures)} invalid signatures",
        f"savings on those failures were {failures[0]:.2f} and {failures[1]:.2f} ms",
        f"{min(costs):.2f}–{max(costs):.2f} ms in the valid cases",
        f"empty-cache median rose from {cold[0]:.2f} to {cold[1]:.2f} ms",
        f"All {len(savings)} valid empty-cache paired intervals included zero",
        f"include {measured.total():,} measurements",
        f"{measured[True]:,} for valid edits and {measured[False]:,} for invalid signatures",
        f"{ROUNDS} measured rounds", f"all {ROUNDS} permutations", f"seed {STUDY['shuffle']}",
        f"delays up to {peak_ns / 1e6:.0f} ms",
        f"passed {checks[True]} snapshots and rejected {checks[False]}",
        f"Each version has {checks.total()} distinct build keys",
    ):
        if claim not in prose:
            raise ValueError(f"README missing result: {claim}")
    return (f"Verified {checks.total()} snapshots and {measured.total():,} measurements. "
            f"The updated driver won {wins} of {pairs} first cached builds.")


def verify(data, readme):
    fields(data, ("schema", "study", "environment", "audit", "identities", "samples_ns",
                  "samples_sha256", "summary"), "archive")
    match(data["schema"], "oil.project-edits.v1", "schema")
    match(data["study"], STUDY, "study")
    match(data["environment"], ENVIRONMENT, "environment")
    match(data["audit"], expected_audit(), "audit")
    locks = {case["lock"] for cases in data["audit"].values() for case in cases.values()}
    match(len(locks), len(MODULES) * len(AUDITED), "distinct locks")
    match(data["identities"], dict.fromkeys(VERSIONS, len(locks)), "identities")
    check_schedule(list(schedule()))
    samples = data["samples_ns"]
    results = statistics(samples)
    match(data["samples_sha256"], digest(samples), "samples_sha256")
    match(data["samples_sha256"], SAMPLE_DIGEST, "published sample digest")
    match(data["summary"], results, "summary")
    return check_readme(readme, results, samples, data["audit"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("recording", type=Path, nargs="?", default=SAVED)
    args = cli.parse_args()
    try:
        data = json.loads(args.recording.read_bytes(), object_pairs_hook=unique_keys)
        print(verify(data, SAVED.with_name("README.md").read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        cli.error(str(error))


if __name__ == "__main__":
    main()
