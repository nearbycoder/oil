"""Profile regex starts and compare two freestanding oawk builds with GNU awk."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

from bench.agent.commands import run

HERE = Path(__file__).resolve().parent
BASE = "967db0a8d8e8c98d6b6dd7c945b9565d7905783c"
SAMPLES_SHA256 = "1a13b91962b0d0f6735bab01f344a858b69ba4673bec6ff114aa253cc4481f6e"
SOURCES = run.freestanding.SOURCES["oawk"]
SEED = "seeds/oil-linux-x64"
REGEX = "tools/oawk/regex.oil"
ROUNDS = 17
sha = run.selfhost.sha
starts = import_module("bench.updates.oawk-starts.run")
NAMES = ("group_totals", "nullable_totals", "class", "case", "empty", "grouped",
         "branches_totals", "unfiltered", "value_decimal", "packed")


def fixtures():
    earlier = {k: (args, data) for k, args, data in starts.fixtures() if k in NAMES}
    for name in NAMES:
        yield name, *earlier[name]
    yield "dense", ["/(abc|abd)/ {n++} END{print n+0}"], (b"abe" * 32 + b"!\n") * 1000
    yield "dynamic", [
        '{p=NR%2 ? "[^ab]d" : "[^cd]e"; if (match($0,p)) n++} END{print n+0}'
    ], b"cd\nzz\n" * 4000


# These counters live in unused regex status cells in temporary copies only.
COUNTERS = {
    "compiles": "fn ar_compile() -> unit needs { native } {",
    "starts": "ar_put(3540000, initial);",
    "transitions": "ar_transition(thread, pc, c, pos, length)",
}


def instrument(root):
    matcher = root / REGEX
    text = matcher.read_text()
    output = []
    for slot, marker in enumerate(COUNTERS.values(), 3410040):
        if text.count(marker) != 1:
            raise ValueError(f"missing or ambiguous profile marker {marker}")
        counter = f"ar_inc({slot});"
        insert = marker + counter if marker.startswith("fn ") else counter + marker
        text = text.replace(marker, insert)
        output.append(f"print(cell({slot}));")
    matcher.write_text(text)
    main = root / "tools/oawk/main.oil"
    body = main.read_text().rstrip()
    if not body.endswith("}"):
        raise ValueError("cannot locate end of main")
    main.write_text(body[:-1] + "; " + " ".join(output) + "\n}\n")


def compile_tool(root, binary, target="linux-x64"):
    subprocess.run([root / SEED, "build", *SOURCES, "-o", binary, "--target", target],
                   cwd=root, env={}, check=True)
    run.check_elf(binary.read_bytes(), target)


def source_tree(work):
    files = [*SOURCES, SEED, "SHA256SUMS"]
    run.selfhost.archive(work, BASE, ["bootstrap/" + name for name in files])
    root = work / "bootstrap"
    if [sha((root / SEED).read_bytes()), SEED] not in [
            line.split() for line in (root / "SHA256SUMS").read_text().splitlines()]:
        raise ValueError("seed checksum mismatch")
    (root / SEED).chmod(0o700)
    return root


def build(work):
    tools = {"gawk": Path(shutil.which("gawk")).resolve()}
    sources = {}
    for side in run.SIDES:
        root = source_tree(work / side)
        if side == "after":
            shutil.copyfile(run.selfhost.ROOT / "bootstrap" / REGEX, root / REGEX)
        sources[side] = {name: sha((root / name).read_bytes()) for name in [SEED, *SOURCES]}
        for suffix, target in [("", "linux-x64"), ("-arm64", "linux-arm64")]:
            binary = tools[side + suffix] = work / ("oawk-" + side + suffix)
            compile_tool(root, binary, target)
        instrument(root)
        binary = tools[side + "-profile"] = work / ("profile-" + side)
        compile_tool(root, binary)
    return tools, sources


def fixture_info(args, data):
    return dict(args=args, records=data.count(b"\n"), input_bytes=len(data), input_sha256=sha(data))


def replay(work, tools, emulator):
    rows = {}
    for name, args, data in fixtures():
        path = work / name
        path.write_bytes(data)
        row = rows[name] = fixture_info(args, data)
        # Use the same adjacent-pair schedule as the earlier lookup study.
        row["bawk_skip"] = "GNU awk is the only peer in this run"
        row["profile"] = {}
        for label, binary in tools.items():
            command, env = [binary, *args], run.ENV
            if label.endswith("-arm64"):
                command.insert(0, emulator)
                env = {**os.environ, **env}
            with path.open("rb") as src:
                result = subprocess.run(command, stdin=src, env=env, capture_output=True, timeout=60)
            if label == "gawk":
                row["expected"] = result.stdout.decode()
            if label.endswith("-profile"):
                lines = result.stdout.splitlines(keepends=True)
                counts = [int(x) for x in lines[-len(COUNTERS):]]
                row["profile"][label.removesuffix("-profile")] = dict(zip(COUNTERS, counts, strict=True))
                result.stdout = b"".join(lines[:-len(COUNTERS)])
            run.validate("oawk", result, row["expected"].encode())
    return rows


def table(rows):
    yield "| Case | Before | After | Change | Paired ms [95% interval] | Wins | GNU awk |"
    yield "|---|---:|---:|---:|---:|---:|---:|"
    for name, row in rows.items():
        m, p = row["median_ms"], row["after_minus_before"]
        change = 100 * (m["after"] / m["before"] - 1)
        lo, hi = p["ci_ms"]
        yield (f"| {name} | {m['before']:.3f} | {m['after']:.3f} | {change:+.2f}% | "
               f"{p['median_ms']:+.3f} [{lo:+.3f}, {hi:+.3f}] | {p['wins']} | {m['gawk']:.3f} |")


def check(saved):
    rows = saved["cases"]
    prior = json.loads((HERE.parent / "oawk-literals/samples.json").read_bytes())["cases"]
    outputs = {name: prior[name]["expected"] for name in NAMES}
    outputs.update(dense="0\n", dynamic="4000\n")
    if list(rows) != list(outputs) or saved["baseline"] != BASE or saved["runs"] != ROUNDS:
        raise ValueError("unexpected study inputs")
    if (saved["seed"], saved["warmups"], saved["env"]) != (run.SEED, run.WARMUPS, run.ENV):
        raise ValueError("unexpected schedule parameters")
    for name, args, data in fixtures():
        row = rows[name]
        expected = fixture_info(args, data)
        expected.update(expected=outputs[name], **starts.lookup.statistics(row["samples_ns"]))
        if any(row[k] != v for k, v in expected.items()):
            raise ValueError(f"{name}: fixture, output or summary differs")
        if len(row["samples_ns"]) != ROUNDS or len(row["warmups_ns"]) != run.WARMUPS:
            raise ValueError(f"{name}: wrong trial count")
    trials = {(k, phase): iter(v[phase]) for k, v in rows.items()
              for phase in ("warmups_ns", "samples_ns")}
    for name, phase, order in starts.lookup.schedule(rows, ROUNDS):
        trial = next(trials[name, phase])
        if list(trial) != order or any(type(t) is not int or t <= 0 for t in trial.values()):
            raise ValueError(f"{name}: invalid measured time or order")
    if "\n".join(table(rows)) not in (HERE / "README.md").read_text():
        raise ValueError("README table differs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check", action="store_true", help="check saved data offline")
    modes.add_argument("--replay", action="store_true", help="rebuild and check outputs and profiles")
    modes.add_argument("--measure", action="store_true", help="profile, replay, and time a new sample")
    parser.add_argument("--core", type=int, default=12)
    args = parser.parse_args()
    if not args.measure:
        raw = (HERE / "samples.json").read_bytes()
        if sha(raw) != SAMPLES_SHA256:
            raise ValueError("saved sample digest differs")
        saved = json.loads(raw)
        check(saved)
        if args.check:
            print("Verified fixtures, outputs, schedule, statistics and table.")
            return
    emulator = os.environ.get("QEMU_AARCH64")
    if not emulator or not shutil.which("gawk"):
        parser.error("set QEMU_AARCH64 and put GNU awk on PATH")
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        tools, sources = build(work)
        images = {name: dict(sha256=sha(path.read_bytes()), bytes=path.stat().st_size)
                  for name, path in tools.items()}
        rows = replay(work, tools, emulator)
        if args.replay:
            if saved["sources"] != sources or saved["build"] != images:
                raise ValueError("sources or executable hashes differ")
            for name, row in rows.items():
                if any(saved["cases"][name][k] != v for k, v in row.items()):
                    raise ValueError(f"{name}: replay differs")
            print("Replayed both versions on x64 and ARM64, including x64 profiles.")
            return
        cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                   if line.startswith("model name"))
        saved = dict(baseline=BASE, sources=sources, build=images, cpu=cpu, platform=platform.platform(),
                     gawk=subprocess.check_output([tools["gawk"], "--version"], env=run.ENV, text=True).splitlines()[0],
                     qemu=subprocess.check_output([emulator, "--version"], text=True).splitlines()[0],
                     core=args.core, seed=run.SEED, warmups=run.WARMUPS, runs=ROUNDS, env=run.ENV, cases=rows)
        starts.lookup.measure(work, tools, saved)
        print(json.dumps(saved, indent=2))


if __name__ == "__main__":
    main()
