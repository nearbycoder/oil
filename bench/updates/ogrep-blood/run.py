"""Verify or measure freestanding ogrep, bgrep and rg on fixed-string occurrence searches."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import random
import shlex
from shutil import which
from statistics import median
import subprocess
import tempfile

from bench.agent.commands import run

HERE = Path(__file__).resolve().parent
prior = import_module("bench.updates.ogrep-occurrences.run")
sha = run.selfhost.sha
SOURCE = "b473d44479463ec13d745a41757ee94675079e04"
COMPILER = "90b6e9ec7edc34bef886fd11d4800dc83a3d68ea"
COMPILER_FILES = {
    "SHA256SUMS": "91d18cd952d87d983e5033526072e0569f50f6ea328e80ac90ac22bf130ac482",
    "seeds/oil-linux-x64": "d862ca1d0dd22240af775b937572491e2052d8658acd0bda3f5e5baebcc7a860",
    "seeds/oil-linux-arm64": "8f9ddb1a31a3a829558495ccd9d5744ff05c3b36c7086903a5fabe0fb6440e03",
}
ORIGINAL = "f82dcf03fa3028cf837fcef6ff57d4b97a90081702a23d8523e73ea0d8eda5c8"
SAMPLES = "b1653d1221dbcfb47384d5bfc66f26912a7298fa0d070dd6a5d2e2d893be6a93"
TOOLS = ("ogrep", "bgrep", "rg")
FLAGS = ["--no-config", "-j1"]
RUNS, WARMUPS, SEED = 51, 2, 91407


def metadata():
    raw = (HERE.parent / "ogrep-occurrences/samples.json").read_bytes()
    if sha(raw) != ORIGINAL:
        raise ValueError("original workload definitions changed")
    original = json.loads(raw)
    inputs, rows, expected = {}, {}, {}
    for fixture, data, cases in prior.fixtures():
        for cmd in cases:
            if cmd[-2] not in ("-Fo", "-Foc", "--count-matches"):
                continue
            inputs[fixture] = data
            name = f"{fixture}/{cmd[-2]}/{cmd[-1].rstrip()}"
            expected[name] = prior.prior.oracle(data, cmd)
            status, stdout, _ = expected[name]
            row = dict(fixture=fixture, args=list(cmd), status=status, input_bytes=len(data),
                       input_sha256=sha(data), stdout_bytes=len(stdout), stdout_sha256=sha(stdout))
            if any(original["cases"][name][k] != v for k, v in row.items()):
                raise ValueError(f"{name}: changed workload or oracle")
            rows[name] = row
    if len(rows) != 10:
        raise ValueError("expected all ten occurrence workloads")
    pins = dict(source_revision=SOURCE, compiler_revision=COMPILER, compiler_files=COMPILER_FILES,
                sources=original["build"]["sources"]["after"], bgrep_sha256=run.blood_hashes()["bgrep"],
                rg_sha256=original["build"]["executables"]["rg"]["sha256"])
    return pins, inputs, rows, expected


def build(work, pins, bgrep, rg, emulator):
    tools = {"bgrep": bgrep, "rg": rg}
    for label, exe in tools.items():
        if sha(exe.read_bytes()) != pins[label + "_sha256"]:
            raise ValueError(f"{label}: expected the exact reference binary")
    help_text = subprocess.check_output([bgrep, "--help"], env=run.ENV)
    for option in (b"--fixed-strings", b"--only-matching", b"--count-matches"):
        if option not in help_text:
            raise ValueError(f"bgrep does not advertise {option!r}")
    compiler = prior.archive(work / "compiler", COMPILER, COMPILER_FILES)
    root = prior.archive(work / "sources", SOURCE, pins["sources"])
    checks = [line.split() for line in (compiler / "SHA256SUMS").read_text().splitlines()]
    for name in ("seeds/oil-linux-x64", "seeds/oil-linux-arm64"):
        if [h for h, p in checks if p == name] != [COMPILER_FILES[name]]:
            raise ValueError(f"seed mismatch for {name}")
        (compiler / name).chmod(0o700)
    args = ["build", *pins["sources"], "-o"]
    for label, arch in (("ogrep", "linux-x64"), ("arm64", "linux-arm64")):
        image = tools[label] = work / label
        other = work / ("second-" + arch)
        subprocess.run([compiler / "seeds/oil-linux-x64", *args, image, "--target", arch],
                       cwd=root, check=True, env={})
        subprocess.run([emulator, compiler / "seeds/oil-linux-arm64", *args, other, "--target", arch],
                       cwd=root, check=True)
        run.check_elf(image.read_bytes(), arch)
        if image.read_bytes() != other.read_bytes():
            raise ValueError(f"{arch}: seeds produced different executables")
    info = {k: dict(bytes=p.stat().st_size, sha256=sha(p.read_bytes())) for k, p in tools.items()}
    versions = {k: subprocess.check_output([p, "--version"], text=True).splitlines()[0]
                for k, p in (("bgrep", bgrep), ("rg", rg), ("qemu-aarch64", emulator))}
    return tools, info, versions


def probes():
    for name, data, pattern, count in (
        ("multiple", b"fn fn x\nfn x\n", "fn ", 3),
        ("overlap", b"x\nababa\naba\n", "aba", 2),
        ("unicode", "café\né猫 éé\n".encode(), "é", 4),
        ("nul", b"fn fn x\0fn x\0", "fn ", 3),
    ):
        sep = b"\0" if name == "nul" else b"\n"
        for mode in ("-Fo", "-Foc", "-F --count-matches"):
            output = ((pattern.encode() + sep) * count if mode == "-Fo"
                      else str(count).encode() + sep)
            args = (["--null-data"] if name == "nul" else []) + mode.split() + [pattern]
            yield name + "/" + mode, data, args, (0, output, b"")


def replay(work, tools, emulator, inputs, rows, expected):
    for key, data in inputs.items():
        case = work / key
        (case / "tree").mkdir(parents=True)
        (case / "source").write_bytes(data)
    errors = {}

    def verify(name, args, want, *, case=None, payload=None):
        for label, exe in tools.items():
            cmd = [exe, *FLAGS, *args]
            env = run.ENV
            if label == "arm64":
                cmd.insert(0, emulator)
                env = {**os.environ, **run.ENV}
            if case is None:
                proc = subprocess.run(cmd, cwd=work, input=payload, env=env, capture_output=True, timeout=60)
            else:
                with (case / "source").open("rb") as src:
                    proc = subprocess.run(cmd, cwd=case / "tree", stdin=src, env=env,
                                          capture_output=True, timeout=60)
            if prior.result(proc) != want:
                errors.setdefault(name, {})[label] = dict(
                    status=proc.returncode, stdout_bytes=len(proc.stdout), stdout_sha256=sha(proc.stdout),
                    prefix=repr(proc.stdout[:120]), stderr=repr(proc.stderr[:1024]),
                )

    for name, row in rows.items():
        verify(name, row["args"], expected[name], case=work / row["fixture"])
    for name, data, args, want in probes():
        verify(name, args, want, payload=data)
    return errors


def schedule(rows):
    rng = random.Random(SEED)
    for i in range(RUNS + WARMUPS):
        for name in rng.sample(list(rows), len(rows)):
            phase = "warmups_ns" if i < WARMUPS else "samples_ns"
            yield name, phase, rng.sample(TOOLS, len(TOOLS))


def summary(samples):
    ms = {label: [[s[label] / 1e6] for s in samples] for label in TOOLS}
    result = {"median_ms": {k: median(t[0] for t in v) for k, v in ms.items()}}
    for peer in ("bgrep", "rg"):
        result["ogrep_minus_" + peer] = run.gaps.paired_wall(ms["ogrep"], ms[peer])
    return result


def table(rows):
    yield ("| Fixed search | Stride | ogrep | bgrep | rg | ogrep − bgrep [95% interval] | "
           "ogrep − rg [95% interval] |")
    yield "|---|---:|---:|---:|---:|---:|---:|"
    hits = [f"{stride}/{flag}/fn" for flag in ("-Fo", "--count-matches") for stride in (1009, 17, 2)]
    for name in [*hits, *(k for k in rows if k not in hits)]:
        row = rows[name]
        m = row["median_ms"]
        yield (f"| `{shlex.join(row['args'])}` | {row['fixture']} | {m['ogrep']:.3f} | "
               f"{m['bgrep']:.3f} | {m['rg']:.3f} | {prior.difference(row['ogrep_minus_bgrep'])} | "
               f"{prior.difference(row['ogrep_minus_rg'])} |")


def check(config, fixtures):
    data = (HERE / "samples.json").read_bytes()
    if sha(data) != SAMPLES:
        raise ValueError("saved samples changed")
    saved = json.loads(data)
    if any(saved[key] != value for key, value in config.items()) or saved["host"]["core"] != 14:
        raise ValueError("changed build pins or measurement protocol")
    for label in ("bgrep", "rg"):
        if saved["executables"][label]["sha256"] != config["pins"][label + "_sha256"]:
            raise ValueError(f"{label}: executable differs from reference")
    rows = saved["cases"]
    if list(rows) != list(fixtures):
        raise ValueError("workloads changed")
    for name, row in rows.items():
        if len(row["warmups_ns"]) != WARMUPS or len(row["samples_ns"]) != RUNS:
            raise ValueError(f"{name}: changed trial count")
        fields = {**fixtures[name], **summary(row["samples_ns"])}
        if any(row[k] != v for k, v in fields.items()):
            raise ValueError(f"{name}: changed fixture, oracle or paired summary")
    trials = {(name, phase): iter(row[phase]) for name, row in rows.items()
              for phase in ("warmups_ns", "samples_ns")}
    for name, phase, labels in schedule(rows):
        trial = next(trials[name, phase])
        if list(trial) != labels or any(type(ns) is not int or ns <= 0 for ns in trial.values()):
            raise ValueError(f"{name}: invalid execution order or duration")
    if "\n".join(table(rows)) not in (HERE / "README.md").read_text():
        raise ValueError("README table differs from samples")
    return saved


def measure(work, tools, rows, expected):
    for row in rows.values():
        row.update(warmups_ns=[], samples_ns=[])
    for name, phase, order in schedule(rows):
        row, trial = rows[name], {}
        for label in order:
            cmd = [tools[label], *FLAGS, *row["args"]]
            ns, proc = run.invoke(work / row["fixture"], "ogrep", cmd)
            if prior.result(proc) != expected[name]:
                raise ValueError(f"{name}: {label} changed result during measurement")
            trial[label] = ns
        row[phase].append(trial)
    for row in rows.values():
        row.update(summary(row["samples_ns"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--measure", action="store_true")
    parser.add_argument("--core", type=int, default=14)
    parser.add_argument("--bgrep", type=Path, default=which("bgrep"))
    parser.add_argument("--rg", type=Path, default=which("rg"))
    args = parser.parse_args()
    pins, inputs, rows, expected = metadata()
    config = dict(pins=pins, common_flags=FLAGS, child_environment=run.ENV, seed=SEED,
                  runs=RUNS, warmups=WARMUPS, extra_probes=len(list(probes())))
    if not args.measure:
        saved = check(config, rows)
        if args.check:
            print("Verified pins, oracle, 10 workloads, trial order, paired statistics and table.")
            return
    emulator = which(os.environ.get("QEMU_AARCH64", "qemu-aarch64"))
    if not emulator or not args.bgrep or not args.rg:
        parser.error("supply --bgrep, --rg and QEMU_AARCH64")
    if args.measure:
        if args.core not in os.sched_getaffinity(0):
            parser.error("choose an available logical CPU")
        os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        tools, info, versions = build(work, pins, args.bgrep.resolve(), args.rg.resolve(), emulator)
        errors = replay(work, tools, emulator, inputs, rows, expected)
        if errors:
            raise ValueError("refusing comparisons after failed checks\n" + json.dumps(errors, indent=2))
        if args.replay:
            if info != saved["executables"]:
                raise ValueError("replayed executables differ from the study")
            print("Verified identical builds from both seeds and replayed 10 cases and 12 probes.")
            return
        measure(work, tools, rows, expected)
        report = dict(**config, host=run.selfhost.host(args.core), executables=info, versions=versions,
                      filesystem=subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip(),
                      cases=rows)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
