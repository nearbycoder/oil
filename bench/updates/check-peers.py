"""Check a saved oil.agent.commands.v1 study and recompute after-minus-peer times."""

import argparse
import json
import statistics
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from bench.agent.commands import run
from bench.agent.regression import compare


SAVED = Path(__file__).with_name("commands-8d822e8.json")
# Pin the archived samples too. Recomputed medians alone cannot detect
# changes in the tails. Sorting keys makes these insensitive to formatting.
ARCHIVES = {
    "commands.json": "54bb8e973e82f308d2ac50d466a5f936ea459f31e0ba9b15f4e45496ae215e31",
    "command-followup.json": "5a116c3774de69e8a7c9b23659a08cf7af631e3e944419c0bce88e49dc2cc8fb",
    "commands-8d822e8.json": "98740f2922de78b958a4ac3424a06beae733cc919fc64845d13b9a2cacf9d3fc",
}
# For a new timing run at a known revision, verify the seed, source
# digests and executable sizes and hashes against independent run.build
# results without invoking a compiler or a command from the report.
BUILDS = {
    "07b14d6ead15143dac2b9739de4f89408eaf2653": "78f43a985385d82936d464a235df16ee2b964af2e66cafb6f7188a540dbac099",
    "cfef96e6bdd37c543a23e25c742086e4d684f006": "3cbed74eb124dca2a3b6ef76175bfff94c04efea53b431b16c8e9121983af1ba",
    "ea3d089a172ac986c498b31bb129bc74c1742d58": "ba97e99e223364edb9e61405d11e3963938b6efb1359d982c45c3341aa61f00c",
    "8d822e80b956ea03289a95ef103cd54b53533f49": "8225a78388316711c4b585d8257c97518e5a0c9e261338619c32c30763845442",
}
# From run.fixtures() on tmpfs. Only allocated disk usage can depend on
# the filesystem. All comparable runs must have the same input bytes.
INPUTS = "d8c7965c35170a4e6fd9619c9a7d83853768775b816680ca3b394b502b10869e"
OUTPUTS = {
    "ofd": (81920, "a01ca76c63c8163af6ccc4db602419b73c9160a3d7bf35379a79e77f61119632"),
    "ogrep": (4, run.selfhost.sha(b"150\n")),
    "oawk": (9, run.selfhost.sha(b"74925000\n")),
    "ojq": (800000, run.selfhost.sha(b"true\nfalse\nnull\n" * 50000)),
    "odu": (8, run.selfhost.sha(b"40960\t.\n")),
}


def digest(value):
    return run.selfhost.sha(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def check_metadata(data):
    if data["schema"] != "oil.agent.commands.v1" or data["clock"] != "perf_counter_ns":
        raise ValueError("expected an Oil command study timed with perf_counter_ns")
    if (type(data["runs"]) is not int or data["runs"] < 1 or type(data["warmups"]) is not int
            or data["warmups"] != run.WARMUPS or type(data["random_seed"]) is not int
            or data["random_seed"] != run.SEED):
        raise ValueError("invalid rounds, warmups or random seed")
    if len(data["order"]) != data["runs"] + run.WARMUPS:
        raise ValueError("incomplete round schedule")
    env = data["environment"]
    if (type(env["core"]) is not int or env["core"] < 0 or env["child_environment"] != run.ENV
            or any(not isinstance(env[k], str) or not env[k].strip()
                   for k in ("platform", "filesystem", "cpu", "python"))):
        raise ValueError("invalid host or child environment")
    for field in ("loadavg_start", "loadavg_end"):
        if len(env[field]) != 3 or any(not run.gaps.finite_number(n) or n < 0 for n in env[field]):
            raise ValueError(f"invalid {field}")
    if digest(data["inputs"]) != INPUTS or data["results"].keys() != run.CASES.keys():
        raise ValueError("unexpected inputs or command matrix")
    if any(set(data[field]) != set(run.SIDES) for field in ("revisions", "compilers")):
        raise ValueError("missing compiler or revision")
    for side in run.SIDES:
        compare.check_hash(data["revisions"][side], side, 40)
        compiler = data["compilers"][side]
        compare.check_hash(compiler["compiler_sha256"], side)
        sources = compiler["source_sha256"]
        if sources.keys() != run.CASES.keys():
            raise ValueError(f"{side}: incomplete source matrix")
        for name, paths in sources.items():
            if set(paths) != set(run.freestanding.SOURCES[name]):
                raise ValueError(f"{side}/{name}: source list mismatch")
            for path, sha in paths.items():
                compare.check_hash(sha, path)


def participants(name, row):
    native, flags, source = run.CASES[name]
    if row["native"] != native or row["input"] != (source or "tree"):
        raise ValueError(f"{name}: wrong native peer or input")
    commands = {s: [name, *flags] for s in run.SIDES}
    commands[native] = [native, *flags]
    blood, skip = row["blood"], row["blood_skip"]
    if blood is None:
        if not isinstance(skip, str) or not (skip in ("not installed", "executable differs from pinned Blood version")
                                             or skip.startswith("unsupported command or output: ")):
            raise ValueError(f"{name}: invalid Blood exclusion")
    elif blood != "b" + name[1:] or skip is not None:
        raise ValueError(f"{name}: inconsistent Blood peer")
    else:
        args = ["-j", "1", "-skl", "--exclude", "*.r?", "."] if blood == "bdu" else flags
        commands[blood] = [blood, *args]
    if commands.keys() != row["tools"].keys():
        raise ValueError(f"{name}: wrong participants")
    return commands


def analyze(data):
    check_metadata(data)
    pins = run.blood_hashes()
    summary = {}
    for name in run.CASES:
        row = data["results"][name]
        commands = participants(name, row)
        compare.check_hash(row["output_sha256"], name)
        if type(row["output_bytes"]) is not int or row["output_bytes"] <= 0:
            raise ValueError(f"{name}: invalid output length")
        if name != "odu" or data["environment"]["filesystem"] == "tmpfs":
            if (row["output_bytes"], row["output_sha256"]) != OUTPUTS[name]:
                raise ValueError(f"{name}: output oracle mismatch")
        medians, times = {}, {}
        for label, command in commands.items():
            tool = row["tools"][label]
            key = f"{name}/{label}"
            if tool["command"] != command or not isinstance(tool["version"], str) or not tool["version"].strip():
                raise ValueError(f"{key}: command or version mismatch")
            if label in run.SIDES and tool["version"] != data["revisions"][label]:
                raise ValueError(f"{key}: revision mismatch")
            compare.check_hash(tool["executable_sha256"], key)
            if type(tool["executable_bytes"]) is not int or tool["executable_bytes"] < 1:
                raise ValueError(f"{key}: invalid executable size")
            if label == row["blood"]:
                version = run.freestanding.run.PINS[label]["version"]
                if tool["executable_sha256"] != pins[label] or tool["version"] != f"{label} {version}":
                    raise ValueError(f"{key}: Blood pin mismatch")
            compare.check_times(tool["warmups_ns"], run.WARMUPS, f"{key} warmup")
            compare.check_times(tool["samples_ns"], data["runs"], key)
            medians[label] = statistics.median(tool["samples_ns"]) / 1e6
            if not run.gaps.finite_number(tool["median_ms"]) or tool["median_ms"] != medians[label]:
                raise ValueError(f"{key}: incorrect median")
            # Match the runner's conversion before subtraction, retaining
            # sample order so peers are compared within the same round.
            times[label] = [[n / 1e6] for n in tool["samples_ns"]]
        paired = {label: run.gaps.paired_wall(times["after"], values)
                  for label, values in times.items() if label != "after"}
        if digest(paired["before"]) != digest(row["paired_after_minus_before"]):
            raise ValueError(f"{name}: incorrect paired statistics")
        summary[name] = {"median_ms": medians, "after_minus": paired, "blood_skip": row["blood_skip"]}
    if data["order"] != run.schedule(data["results"], data["runs"] + run.WARMUPS):
        raise ValueError("round schedule differs from runner")
    for side, revision in data["revisions"].items():
        tools = {name: row["tools"][side] for name, row in data["results"].items()}
        images = {k: [t["executable_bytes"], t["executable_sha256"]] for k, t in tools.items()}
        if revision in BUILDS and digest([data["compilers"][side], images]) != BUILDS[revision]:
            raise ValueError(f"{side}: pinned build metadata mismatch")
    return summary


def check(path):
    data = json.loads(path.read_bytes(), object_pairs_hook=compare.unique_keys)
    results = analyze(data)
    pin = ARCHIVES.get(path.name) if path.parent.resolve() == SAVED.parent.resolve() else None
    if pin and digest(data) != pin:
        raise ValueError(f"{path.name}: archived data changed")
    return {"revisions": data["revisions"], "runs": data["runs"], "archive_verified": bool(pin),
            "results": results}


def compact(report):
    before, after = (report["revisions"][s][:7] for s in run.SIDES)
    mode = "pinned archive" if report["archive_verified"] else "unarchived run"
    yield f"{before} -> {after}   {report['runs']} rounds   {mode}   wall time in ms"
    yield "Oil     after    peer    median    after - peer [95% interval]       wins"
    for name, row in report["results"].items():
        medians = row["median_ms"]
        for label, pair in row["after_minus"].items():
            ci = pair["interval_95_ms"]
            bounds = "[n/a]" if ci is None else f"[{ci[0]:+.3f}, {ci[1]:+.3f}]"
            yield (f"{name:6} {medians['after']:6.3f}  {label:6} {medians[label]:7.3f}  "
                   f"{pair['median_ms']:+9.3f} {bounds:23} {pair['wins']:3}/{report['runs']}")
        if row["blood_skip"]:
            yield f"{name} skipped Blood ({row['blood_skip']})"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, nargs="?", default=SAVED)
    parser.add_argument("--json", action="store_true", help="emit unrounded medians, wins, ties, losses and intervals")
    args = parser.parse_args()
    try:
        report = check(args.report)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False) if args.json else "\n".join(compact(report)))
