"""Pair Linux x64 Oil compilers from local Git objects on a fixed source corpus."""

import argparse
import json
import os
import platform
import random
import struct
import subprocess
import tempfile
from datetime import datetime, timezone
from itertools import pairwise
from pathlib import Path

from bench import freestanding, selfhost
from bench.agent.regression import compare
from bench.language import run as language
from bench.language.workloads import Case

# Endpoints and every intervening change to the Linux x64 seed.
REVISIONS = (
    "048f3c538ccd790daed0a18ab886b20e1542025e",
    "bd2505a01e5ed7e38ef051beaf09c4ae136293ef",
    "6ffb722afc965da7832fc6912dd8db105eb824ef",
    "5a3682a9bfc1a4272ed7ff3a3b30bd20651013de",
    "a2fec08c300bb5cc529e870fd6239518d41fb31f",
    "1e0e2619b1093ef319f6d583dfc8a45e1d6bacad",
)
BASE = REVISIONS[-1]
HOST = "linux-x64"
SEED = "bootstrap/seeds/oil-linux-x64"
RUNS, WARMUPS, RANDOM_SEED = 61, 2, 73547
PROBES = ("oil", "ojq", "many_functions", "fanout", "records")
APPS = {
    "oil": ["oil.oil"],
    **freestanding.SOURCES,
    "ofmt": [f"tools/ofmt/{s}.oil" for s in ("io", "lex", "groups", "layout", "main")],
    "oindex": [
        "tools/oindex/scan.oil", "tools/oindex/declarations.oil", "tools/oindex/links.oil",
        "tools/oindex/query.oil", "tools/oindex/buffer.oil", "tools/oindex/json.oil",
        "tools/olint/builtins.oil", "tools/oindex/rename.oil", "tools/oindex/main.oil",
    ],
}

# Arguments, stdin and expected stdout for one untimed invocation per tool image.
SMOKE = {
    "ogrep": (["-F", "-n", "oil"], b"no\noil\n", b"2:oil\n"),
    "ofd": (["-j", "1", "-H", "-I", "-t", "f", "-e", "oil", "", "."], b"", b"./a.oil\n"),
    "odu": (["-sbl", "a.oil"], b"", b"5\ta.oil\n"),
    "ojq": (["-r", ".user.name"], b'{"user":{"name":"Ada"}}\n', b"Ada\n"),
    "oawk": (["-F,", "{ s += $2 } END { print s }"], b"1,3\n2,4\n", b"7\n"),
    "ofmt": ([], b"fn main()->unit{}", b"fn main() -> unit {}\n"),
    "oindex": (["--name", "missing"], b"fn main()->unit{}",
               b'{"schema":"oil.index.v1","ok":true,"bytes":17,"tokens":8,"files":'
               b'[{"path":null,"start":0,"bytes":17}],"total":1,"declarations":[],"matched":0}\n'),
}


def records():
    source = "record Entry(id: u16, count: u8);\nenum Item { Row(Entry), Empty(bool) }\n"
    source += "".join(
        f"fn change{i}(e: Item) -> Entry {{ match e {{ Item.Row(x) {{ Entry(count: {i % 256}, ..x) }} "
        f"Item.Empty(b) {{ Entry({i}, 0) }} }} }}\n"
        for i in range(1024)
    )
    source += (
        "fn main() -> unit needs { stdout } { let r = change1023(Item.Row(Entry(2, 1))); "
        "print(r.id); print(r.count); print(change512(Item.Empty(true)).id) }\n"
    )
    return Case("records", {"main.oil": source.encode()}, b"2\n255\n512\n")


class Mapped(Case):
    def arguments(self, target):
        return ["build", "--map", "image.map", *super().arguments(target)[1:]]


def identity(data):
    return {"bytes": len(data), "sha256": selfhost.sha(data)}


def prepare(work):
    """The only inputs read from the checkout are the benchmark helpers."""
    compilers = {}
    for revision in REVISIONS:
        root = work / revision
        paths = {"bootstrap/SHA256SUMS", SEED}
        if revision == BASE:
            paths.add("bootstrap/seeds/oil-linux-arm64")
            paths.update(f"bootstrap/{path}" for files in APPS.values() for path in files)
        selfhost.archive(root, revision, paths)
        manifest = (root / "bootstrap/SHA256SUMS").read_text().splitlines()
        for path in sorted(paths):
            if path.startswith("bootstrap/seeds/"):
                digest = selfhost.sha((root / path).read_bytes())
                if manifest.count(f"{digest}  {path.removeprefix('bootstrap/')}") != 1:
                    raise ValueError(f"wrong seed digest for {revision}/{path}")
        (root / SEED).chmod(0o700)
        compilers[revision] = identity((root / SEED).read_bytes())

    cases = {name: case for name, (case, _) in compare.synthetic_inputs().items()}
    cases["records"] = records()
    language.prepare(work, cases)
    root = work / BASE / "bootstrap"
    for name, files in APPS.items():
        cases[name] = Case(name, {file: (root / file).read_bytes() for file in files}, b"")
    inputs = {
        name: {"files": list(case.files), **identity(b"\n".join(case.files.values()))}
        for name, case in cases.items()
    }
    return cases, {"compilers": compilers, "source_revision": BASE, "inputs": inputs}


def jobs(cases):
    # (compiler before, compiler after, input, target). Only map/ changes flags.
    pairs = {
        f"total/{name}/{target}": (REVISIONS[0], BASE, name, target)
        for name in cases for target in compare.TARGETS
    }
    for left, right in pairwise(REVISIONS):
        for name in PROBES:
            pairs[f"{right[:7]}/{name}"] = (left, right, name, HOST)
    for name in PROBES:
        pairs[f"map/{name}"] = (BASE, BASE, name, HOST)
    return pairs


def smoke(work, exe, case, target, runner, image):
    if case.name == "oil":
        if image != (work / BASE / "bootstrap/seeds" / f"oil-{target}").read_bytes():
            raise ValueError("self-build differs from pinned seed")
    elif case.name in SMOKE:
        args, data, expected = SMOKE[case.name]
        proc = subprocess.run(
            [*runner, exe, *args], cwd=work / "smoke", input=data, capture_output=True, timeout=15
        )
        if (proc.returncode, proc.stdout, proc.stderr) != (0, expected, b""):
            raise ValueError(f"tool smoke test failed: {proc}")
    else:
        language.execute(exe.parent, runner, target, case, image)


def map_info(data, image):
    magic, cpu, length, checksum, _, _, functions, points = struct.unpack_from("<8s7Q", data)
    h = 14695981039346656037
    for byte in image:
        h = ((h ^ byte) * 1099511628211) & ((1 << 64) - 1)
    if (magic, cpu, length, checksum) != (b"oil.map1", 62, len(image), h):
        raise ValueError("map header does not match image")
    return {**identity(data), "functions": functions, "points": points}


def collect(work, report, replay=False):
    cases, metadata = prepare(work)
    report.update(metadata, outputs={}, maps={})
    pairs = jobs(cases)
    runners = {t: language.runner(t, HOST) for t in compare.TARGETS}
    (work / "smoke").mkdir()
    (work / "smoke/a.oil").write_bytes(b"main\n")
    images, maps = {}, {}

    def invoke(revision, name, target, mapped=False):
        case = cases[name]
        if mapped:
            case = Mapped(name, case.files, case.stdout)
        directory = work / BASE / "bootstrap" if name in APPS else work / name
        path = directory / "image"
        elapsed, image = language.invoke(work / revision / SEED, directory, case, target)
        key = f"{name}/{target}"
        if key not in images:
            if (image[:6] != b"\x7fELF\x02\x01" or
                    int.from_bytes(image[18:20], "little") != language.MACHINES[target]):
                raise ValueError(f"wrong ELF for {key}")
            smoke(work, path, case, target, runners[target], image)
            images[key] = image
            report["outputs"][key] = identity(image)
        elif image != images[key]:
            raise ValueError(f"{key}: output changed to {identity(image)}")
        path.unlink()
        if mapped:
            sidecar = directory / "image.map"
            data = sidecar.read_bytes()
            if key not in maps:
                report["maps"][key] = map_info(data, image)
                maps[key] = data
            elif data != maps[key]:
                raise ValueError(f"{key}: map changed to {identity(data)}")
            sidecar.unlink()
        return elapsed

    # Replay every distinct command once. Keep emulation and checks outside the rounds.
    commands = {}
    for key, (left, right, name, target) in pairs.items():
        commands[left, name, target, False] = None
        commands[right, name, target, key.startswith("map/")] = None
    for command in commands:
        try:
            invoke(*command)
        except Exception as error:
            report["failures"].append({"preflight": command, "error": str(error)})
            raise
    if replay:
        return

    report.update(clock="perf_counter_ns", runs=RUNS, warmups=WARMUPS, random_seed=RANDOM_SEED,
                  pair_order_first_side=[], results={})
    rng = random.Random(RANDOM_SEED)
    for key in pairs:
        report["results"][key] = {s: {"warmups_ns": [], "samples_ns": []} for s in compare.SIDES}
    report["environment"]["loadavg_start"] = os.getloadavg()
    for i in range(WARMUPS + RUNS):
        order = []
        report["pair_order_first_side"].append(order)
        for key in rng.sample(list(pairs), len(pairs)):
            left, right, name, target = pairs[key]
            sides = rng.sample(compare.SIDES, 2)
            order.append(f"{key}/{sides[0]}")
            for side in sides:
                after = side == "after"
                try:
                    elapsed = invoke(right if after else left, name, target,
                                     after and key.startswith("map/"))
                except Exception as error:
                    report["failures"].append({"round": i + 1, "key": key, "side": side,
                                               "error": str(error)})
                    raise
                series = "warmups_ns" if i < WARMUPS else "samples_ns"
                report["results"][key][side][series].append(elapsed)
    report["environment"]["loadavg_end"] = os.getloadavg()
    report["environment"]["utc_end"] = datetime.now(timezone.utc).isoformat()


def environment(work, core):
    cpu = Path(f"/sys/devices/system/cpu/cpu{core}")
    [emulator] = language.runner("linux-arm64", HOST)
    governor = cpu / "cpufreq/scaling_governor"
    return {
        **selfhost.host(core),
        "utc_start": datetime.now(timezone.utc).isoformat(),
        "affinity": sorted(os.sched_getaffinity(0)),
        "governor": governor.read_text().strip() if governor.exists() else None,
        "siblings": (cpu / "topology/thread_siblings_list").read_text().strip(),
        "filesystem": subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
        "qemu": subprocess.check_output([emulator, "--version"], text=True).splitlines()[0],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new report path (never overwritten)")
    parser.add_argument("--core", type=int, default=18)
    args = parser.parse_args()
    if platform.system() != "Linux" or language.HOST != HOST or args.core not in os.sched_getaffinity(0):
        parser.error("requires Linux x64 and an available logical CPU")
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory(prefix="oil-cost-") as tmp:
        work = Path(tmp)
        report = {"environment": environment(work, args.core), "failures": []}
        with args.output.open("x") as out:
            try:
                collect(work, report)
            finally:
                json.dump(report, out, indent=2, allow_nan=False)
                out.write("\n")


if __name__ == "__main__":
    main()
