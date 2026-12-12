"""Build, verify and run one balanced Linux x64 comparison without downloads."""

import argparse
from importlib import import_module
from itertools import islice, permutations
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import tempfile

from bench import freestanding, run as suite, selfhost
from bootstrap.tests.targets.check_elf import check_elf

walk = import_module("bench.agent.walk-controls.run")
identity = walk.identity
HERE = Path(__file__).resolve().parent
REVISION = "6166a08fd23994547b13de7877473336bab8afb8"
ARCHIVES = {
    "run-1.json": "e2436b0739ce4334ce291aa52c9e1daac2962331b0515f81931f6955d348abcc",
    "run-2.json": "a8f70b6332b1a2ba233b502783e99538b3e7d030d0eb8428a0f633d878f6f556",
}
SEED = "seeds/oil-linux-x64"
BUILD = {
    "revision": REVISION,
    "target": "linux-x64",
    "manifest_sha256": "983dda74a32cff074e53a8f71245b1c02d5745f251f6858062234ee0e49428e0",
    "seed": {"bytes": 299273, "sha256": "4672fc1eb433c8072e0254b39e35a83672d85213aa9772fa1fe4e40d3177dd1e"},
    "oil.oil": {"bytes": 426040, "sha256": "bb66cf4da127764b0457499be367103b5c4317c1236b171beeeef01e6fc54a3e"},
    "stage1_and_rebuild": {"bytes": 304277, "sha256": "8254599664471157373f5c582e0e263932205b7bc03b91d4e0abd83e3f99e65a"},
}
CORE, WARMUPS, ROUNDS = 9, 2, 36
SEEDS = (73547, 868660)
REPEAT = ("count", "allfiles", "find", "usage", "apparent")
EXTRA = {
    "project": ("jq", "bjq", ["-r", ".ok"], "events-short"),
    "compare": ("jq", "bjq", ["-r", ".status == 200"], "events-short"),
    "filter": ("awk", "bawk", ["-F,", "$3 >= 95 { print $2, $1 }"], "csv-short"),
    "arithmetic": ("awk", "bawk", ["-F,", "$3+0 >= 95 { print $2, $1 }"], "csv-short"),
}
CASES = {**freestanding.cases_for(REPEAT), **EXTRA}
ORDERS = tuple(map("".join, permutations("OBN")))


def expect(actual, reference, label):
    if json.dumps(actual, sort_keys=True, allow_nan=False) != json.dumps(reference, sort_keys=True, allow_nan=False):
        raise ValueError(f"unexpected {label}")


def commands(native, blood, flags, _source):
    oil = "o" + blood[1:]
    extra = ["-j", "1"] if blood == "bdu" else []
    return {"O": [f"/lab/{oil}", *flags], "B": [f"/lab/{blood}", *extra, *flags],
            "N": [f"/lab/{native}", *flags]}


def extra_outputs():
    # Independent of the programs and of parsing the generated inputs.
    status = b"".join(b"false\n" if i % 3 == 2 else b"true\n" for i in range(16384))
    selected = b"".join(f"region-{i % 31} item-{i}\n".encode()
                        for i in range(65536) if i * 37 % 100 >= 95)
    return dict(project=status, compare=status, filter=selected, arithmetic=selected)


def protocol():
    refs = []
    for name, digest in ARCHIVES.items():
        data = (HERE.parent / "commands-current" / name).read_bytes()
        expect(suite.sha(data), digest, name)
        refs.append(json.loads(data))
    ref = refs[0]
    meta = ref["environment"]
    images, outputs = {}, {}
    for record in refs:
        expect(record["environment"], meta, "archive environment")
        expect(record["collection"]["meter_sha256"], ref["collection"]["meter_sha256"], "timer")
        for task, case in suite.CASES.items():
            row = record["results"][task]
            output = {"bytes": row["output_bytes"], "sha256": row["sha256"]}
            expect(output, outputs.setdefault(task, output), f"{task} stdout")
            for side, command in commands(*case).items():
                name = Path(command[0]).name
                tool = row["tools"]["oil" if side == "O" else name]
                expect(tool["command"], command, f"{task}/{name} arguments")
                image = {"bytes": tool["executable_bytes"], "sha256": tool["executable_sha256"]}
                expect(image, images.setdefault(name, image), f"{name} archive")
    for name, pin in suite.PINS.items():
        expect(meta["versions"][name], pin["version"], f"{name} version")
    sources = {p: list(map(list, entries.items())) for p, entries in meta["sources"].items()}
    expect({p: list(entries) for p, entries in meta["sources"].items()},
           freestanding.SOURCES, "source order")
    for name, digest in ref["collection"]["harness"].items():
        expect(suite.sha((suite.HERE / name).read_bytes()), digest, name)
    inputs = {
        "source": meta["inputs"]["source"],
        "tree": {"files": 16384, "allocated": "65024\t.\n",
                 "sha256": "f06b0731551bd0f2de40e3554a253525f2df8eaeba99c2c30e57045fc2494339"},
        "events-short": {"bytes": 2328980, "sha256": "309ac6318d98d4038f37d3035de440e08e16b5946f55d14780bbf3264aa4cdb0"},
        "csv-short": {"bytes": 1730667, "sha256": "81c0693ecbab57d2ecb4e401e38da9bbd180c82e96a07b7145081479b06080a7"},
    }
    outputs.update({k: identity(v) for k, v in extra_outputs().items()})
    cases = {task: dict(commands=commands(*case), stdin=case[3], stdout=outputs[task])
             for task, case in CASES.items()}
    versions = {name: version for name, version in meta["versions"].items() if name != "oil"}
    harness = dict(ref["collection"]["harness"])
    for path in (Path(__file__), HERE / "inside.py", Path(walk.__file__), Path(selfhost.__file__)):
        harness[str(path.relative_to(suite.ROOT))] = suite.sha(path.read_bytes())
    return dict(build=BUILD, sources=sources, images=images, versions=versions, archives=ARCHIVES,
                archive_revision=ref["collection"]["revision"],
                archive_compiler_sha256=meta["compiler_sha256"],
                inputs=inputs, cases=cases, core=CORE, warmups=WARMUPS, rounds=ROUNDS,
                columns=["wall_ns", "cpu_ns", "peak_rss_KiB"], sink="/dev/null",
                harness=harness, meter_sha256=ref["collection"]["meter_sha256"])


def build(work, lab, plan):
    paths = {p for files in plan["sources"].values() for p, _ in files}
    paths.update((SEED, "oil.oil", "SHA256SUMS"))
    selfhost.archive(work, REVISION, ["bootstrap/" + p for p in paths])
    boot = work / "bootstrap"
    seed = boot / SEED
    manifest = (boot / "SHA256SUMS").read_bytes()
    expect(suite.sha(manifest), BUILD["manifest_sha256"], "manifest")
    expect([h for h, p in map(str.split, manifest.decode().splitlines()) if p == SEED],
           [BUILD["seed"]["sha256"]], "manifest entry")
    expect(identity(seed.read_bytes()), BUILD["seed"], "seed")
    expect(identity((boot / "oil.oil").read_bytes()), BUILD["oil.oil"], "compiler source")
    seed.chmod(0o700)

    def compile_image(compiler, files, output, expected):
        check = subprocess.check_output([compiler, "check", "--json", "--all", *files],
                                        cwd=boot, env={}, timeout=60)
        report = json.loads(check)
        if not report["ok"] or report["diagnostics"] or report["imageBytes"] != expected["bytes"]:
            raise ValueError(f"{output.name} check failed: {report}")
        subprocess.run([compiler, "build", *files, "-o", output], check=True, cwd=boot, env={}, timeout=60)
        data = output.read_bytes()
        check_elf(data, BUILD["target"])
        expect(identity(data), expected, output.name)

    # The pinned seed predates the compiler source. Require stage 1 == stage 2.
    first, rebuilt = work / "first", work / "rebuilt"
    compile_image(seed, ["oil.oil"], first, BUILD["stage1_and_rebuild"])
    compile_image(first, ["oil.oil"], rebuilt, BUILD["stage1_and_rebuild"])
    if first.read_bytes() != rebuilt.read_bytes():
        raise ValueError("compiler failed to reproduce itself")
    for name, entries in plan["sources"].items():
        for path, digest in entries:
            expect(suite.sha((boot / path).read_bytes()), digest, path)
        compile_image(rebuilt, [p for p, _ in entries], lab / name, plan["images"][name])


def stage_peers(lab, directory, plan):
    for name, expected in plan["images"].items():
        if name in plan["sources"]:
            continue
        path = directory / name if name in suite.PINS else shutil.which(name)
        if not path:
            raise ValueError(f"missing {name}")
        data = Path(path).read_bytes()
        expect(identity(data), expected, name)
        (lab / name).write_bytes(data)
        (lab / name).chmod(0o700)
    for name, expected in plan["images"].items():
        expect(identity((lab / name).read_bytes()), expected, name)
    for name in freestanding.participants(suite.CASES).values():
        version = subprocess.check_output([lab / name, "--version"], text=True).splitlines()[0]
        expect(version, plan["versions"][name], f"{name} version")


def fixtures(lab, plan):
    suite.fixtures(lab)
    for name, count in (("events", 16384), ("csv", 65536)):
        with (lab / name).open("rb") as stream:
            (lab / (name + "-short")).write_bytes(b"".join(islice(stream, count)))
    for name, output in extra_outputs().items():
        (lab / f"{name}.expected").write_bytes(output)
    for name, case in plan["cases"].items():
        expect(identity((lab / f"{name}.expected").read_bytes()), case["stdout"], f"{name} oracle")
    for name, expected in plan["inputs"].items():
        actual = walk.tree_identity(lab / name) if name == "tree" else identity((lab / name).read_bytes())
        expect(actual, expected, name)


def schedule(seed):
    rng = random.Random(seed)
    tasks = list(CASES)
    first = {task: rng.choice(ORDERS) for task in tasks}
    for step in (1, -1):
        yield [[task, first[task][::step]] for task in rng.sample(tasks, len(tasks))]
    for _ in range(ROUNDS // len(ORDERS)):
        orders = {task: rng.sample(ORDERS, len(ORDERS)) for task in tasks}
        for i in range(len(ORDERS)):
            yield [[task, orders[task][i]] for task in rng.sample(tasks, len(tasks))]


def host(work):
    cpu = Path(f"/sys/devices/system/cpu/cpu{CORE}")
    return dict(platform=platform.platform(), python=platform.python_version(),
                cpu=next(line.split(": ", 1)[1] for line in Path("/proc/cpuinfo").read_text().splitlines()
                         if line.startswith("model name")), logical_cpus=os.cpu_count(),
                siblings=(cpu / "topology/thread_siblings_list").read_text().strip(),
                governor=(cpu / "cpufreq/scaling_governor").read_text().strip(),
                filesystem=subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
                clang=subprocess.check_output(["clang", "--version"], text=True).splitlines()[0],
                bwrap=subprocess.check_output(["bwrap", "--version"], text=True).strip())


def collect(directory, seed=None):
    if platform.system() != "Linux" or platform.machine() != "x86_64" or CORE not in os.sched_getaffinity(0):
        raise ValueError("requires Linux x64 with CPU 9 available")
    plan = protocol()
    with tempfile.TemporaryDirectory(prefix="oil-command-options-") as tmp:
        work = Path(tmp)
        lab = work / "lab"
        lab.mkdir()
        machine = host(work)
        expect(machine["filesystem"], "tmpfs", "scratch filesystem")
        expect(machine["clang"], plan["versions"]["clang"], "Clang version")
        build(work, lab, plan)
        stage_peers(lab, directory, plan)
        subprocess.run(["clang", "-O2", suite.HERE / "meter.c", "-o", lab / "meter"],
                       check=True, env={**os.environ, "TMPDIR": tmp})
        expect(suite.sha((lab / "meter").read_bytes()), plan["meter_sha256"], "meter")
        fixtures(lab, plan)
        shutil.copyfile(HERE / "inside.py", lab / "inside.py")
        order = list(schedule(seed)) if seed is not None else []
        data = json.dumps([CORE, plan["cases"], order]).encode()
        result = subprocess.check_output([*walk.jail(lab, lab / "meter"), "/usr/bin/python3",
                                          "-B", "/lab/inside.py"], input=data, timeout=300)
        expect(walk.tree_identity(lab / "tree"), plan["inputs"]["tree"], "tree after timing")
        return dict(plan=plan, host=machine, seed=seed, **json.loads(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood-dir", required=True, type=Path)
    parser.add_argument("--run", required=True, type=int, choices=(1, 2))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a fresh output path")
    record = collect(args.blood_dir, SEEDS[args.run - 1])
    rounds = record.pop("rounds")
    with args.output.open("x") as out:
        print(json.dumps(record, indent=2, allow_nan=False)[:-2] + ',\n  "rounds": [', file=out)
        print(",\n".join("    " + json.dumps(row, allow_nan=False) for row in rounds), file=out)
        print("  ]\n}", file=out)


if __name__ == "__main__":
    main()
