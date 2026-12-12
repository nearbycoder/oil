"""Check or replay ogrep occurrence measurements from pinned local sources."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import random
import shlex
import shutil
from statistics import median
import subprocess
import sys
import tempfile

from bench.agent.commands import run

HERE = Path(__file__).resolve().parent
prior = import_module("bench.updates.ogrep-followup.run")
sha = run.selfhost.sha
VERIFY = "tools/ogrep/verify.py"


def fixtures():
    for key, data, cases in prior.fixtures():
        if key in ("17", "2"):
            cases = [*cases, ("-Fo", "fn ")]
        yield key, data, cases


def schedule(rows, runs):
    rng = random.Random(run.SEED)
    for i in range(run.WARMUPS + runs):
        for name in rng.sample(list(rows), len(rows)):
            groups = [rng.sample(run.SIDES, 2), ["rg"]]
            rng.shuffle(groups)
            phase = "warmups_ns" if i < run.WARMUPS else "samples_ns"
            yield name, phase, [label for group in groups for label in group]


def summaries(samples):
    ms = {k: [[s[k] / 1e6] for s in samples] for k in (*run.SIDES, "rg")}
    result = {"median_ms": {k: median(t[0] for t in v) for k, v in ms.items()}}
    for peer in ("before", "rg"):
        result["after_minus_" + peer] = run.gaps.paired_wall(ms["after"], ms[peer])
    return result


def difference(pairs):
    lo, hi = pairs["interval_95_ms"]
    return f"{pairs['median_ms']:+.3f} [{lo:+.3f}, {hi:+.3f}]"


def tables(rows):
    primary = [f"{stride}/{flag}/fn" for flag in ("-Fo", "--count-matches") for stride in (1009, 17, 2)]
    controls = [name for name in rows if name not in primary]
    for title, names in (("Occurrence workloads", primary), ("Controls", controls)):
        yield (f"| {title} | Stride | Prior | Updated | rg | Updated − prior [95% interval] | "
               "Updated − rg [95% interval] |")
        yield "|---|---:|---:|---:|---:|---:|---:|"
        for name in names:
            row = rows[name]
            m = row["median_ms"]
            yield (f"| `{shlex.join(row['args'])}` | {row['fixture']} | {m['before']:.3f} | "
                   f"{m['after']:.3f} | {m['rg']:.3f} | {difference(row['after_minus_before'])} | "
                   f"{difference(row['after_minus_rg'])} |")
        yield ""


def check(pins):
    raw = (HERE / "samples.json").read_bytes()
    if sha(raw) != pins["samples_sha256"]:
        raise ValueError("saved samples changed")
    saved = json.loads(raw)
    build = saved["build"]
    if (build["revision"] != pins["before"] or saved["host"]["core"] != 14 or
            build["compiler_sha256"] != pins["compiler_files"]["seeds/oil-linux-x64"]):
        raise ValueError("unexpected baseline, CPU or compiler")
    for key, value in dict(random_seed=run.SEED, runs=51, warmups=run.WARMUPS,
                           rg_flags=prior.RG_FLAGS, child_environment=run.ENV).items():
        if saved[key] != value:
            raise ValueError(f"unexpected protocol field {key}")
    folder = HERE.parent / "ogrep-followup"
    for file, digest in pins["prior_study"].items():
        if sha((folder / file).read_bytes()) != digest:
            raise ValueError(f"prior study changed at {file}")
    original = json.loads((folder / "samples.json").read_bytes())
    for name, previous in (("before", "after"), ("rg", "rg")):
        if build["executables"][name] != original["build"]["executables"][previous]:
            raise ValueError(f"{name} differs from the earlier study")
    rows = saved["cases"]
    inputs, expected = {}, {}
    for key, data, cases in fixtures():
        inputs[key] = data
        digest = sha(data)
        for args in cases:
            name = f"{key}/{args[-2]}/{args[-1].rstrip()}"
            expected[name] = prior.oracle(data, args)
            status, stdout, _ = expected[name]
            fields = dict(fixture=key, args=list(args), status=status, input_bytes=len(data),
                          input_sha256=digest, stdout_bytes=len(stdout), stdout_sha256=sha(stdout))
            for row in (rows[name], original["cases"].get(name, {})):
                if row and any(row[k] != v for k, v in fields.items()):
                    raise ValueError(f"{name}: fixture or output mismatch")
    if list(rows) != list(expected) or not original["cases"].keys() <= rows.keys():
        raise ValueError("unexpected workloads or case order")
    for name, row in rows.items():
        if len(row["samples_ns"]) != saved["runs"] or len(row["warmups_ns"]) != run.WARMUPS:
            raise ValueError(f"{name}: invalid round count")
        if any(row[k] != v for k, v in summaries(row["samples_ns"]).items()):
            raise ValueError(f"{name}: summary mismatch")
    trials = {(name, phase): iter(row[phase]) for name, row in rows.items()
              for phase in ("warmups_ns", "samples_ns")}
    for name, phase, labels in schedule(rows, saved["runs"]):
        trial = next(trials[name, phase])
        if list(trial) != labels or any(type(n) is not int or n <= 0 for n in trial.values()):
            raise ValueError(f"{name}: invalid duration or execution order")
    if "\n".join(tables(rows)) not in (HERE / "README.md").read_text():
        raise ValueError("README tables differ from samples")
    return saved, inputs, expected


def archive(work, revision, hashes):
    run.selfhost.archive(work, revision, {"bootstrap/" + p for p in hashes})
    root = work / "bootstrap"
    for path, digest in hashes.items():
        if sha((root / path).read_bytes()) != digest:
            raise ValueError(f"changed file at {revision} {path}")
    return root


def build(work, pins, info, rg, emulator):
    root = archive(work / "compiler", pins["compiler"], pins["compiler_files"])
    manifest = [line.split() for line in (root / "SHA256SUMS").read_text().splitlines()]
    for name in ("seeds/oil-linux-x64", "seeds/oil-linux-arm64"):
        if [h for h, p in manifest if p == name] != [pins["compiler_files"][name]]:
            raise ValueError(f"compiler checksum mismatch for {name}")
        (root / name).chmod(0o700)
    seed = root / "seeds/oil-linux-x64"
    tools = {"rg": rg}
    for side in run.SIDES:
        # The ordered source map in samples.json is the measured compile order.
        sources = info["sources"][side]
        files = dict(sources)
        if side == "after":
            files[VERIFY] = pins["verify_sha256"]
        src = archive(work / side, pins[side], files)
        for arch in (("linux-x64", "linux-arm64") if side == "after" else ("linux-x64",)):
            label = side if arch == "linux-x64" else "arm64"
            image = tools[label] = work / ("ogrep-" + label)
            args = ["build", *sources, "-o"]
            subprocess.run([seed, *args, image, "--target", arch], cwd=src, check=True, env={})
            run.check_elf(image.read_bytes(), arch)
            if side == "after":
                other = work / ("from-arm-" + label)
                subprocess.run([emulator, root / "seeds/oil-linux-arm64", *args, other, "--target", arch],
                               cwd=src, check=True)
                if image.read_bytes() != other.read_bytes():
                    raise ValueError(f"{arch}: seeds produced different binaries")
    for label, path in tools.items():
        expected = pins["arm64"] if label == "arm64" else info["executables"][label]
        if dict(bytes=path.stat().st_size, sha256=sha(path.read_bytes())) != expected:
            raise ValueError(f"{label}: executable differs from the measured build")
    return tools


def binary_inputs():
    for marks in (b"", b"\xef\xbb\xbf"):
        for n in (3, 4095, 4096, 65536, 262144):
            data = marks + b"x\n" * (n // 2) + b"fn a\nbad\0x\nfn b\n"
            for flags in ([], ["-a"], ["--null-data"]):
                yield flags, data
    for encoding in ("utf-8", "utf-16le", "utf-16be", "latin1"):
        for body in ("café\n", "café 猫 🐱\n"):
            if encoding == "latin1" and "猫" in body:
                continue
            for with_nul in (False, True):
                text = (body * 8191)[:8191] + "fn a\n" + "...\n" * 30
                text += ("bad\0x\n" if with_nul else "ok\n") + "fn b\n"
                yield ["-E" + encoding], text.encode(encoding)
    for n in (250, 8192, 262144):
        yield ["-Eutf-8"], b"fn \xf0\x9f" + b"x" * n + b"\nfn fn \xff\n"


def result(proc):
    return proc.returncode, proc.stdout, proc.stderr


def replay(work, tools, emulator, rows, inputs, expected, exceptions):
    commands = {k: [v] for k, v in tools.items()}
    commands["rg"].extend(prior.RG_FLAGS)
    commands["arm64"].insert(0, emulator)
    for key, data in inputs.items():
        case = work / key
        (case / "tree").mkdir(parents=True)
        (case / "source").write_bytes(data)
    for name, row in rows.items():
        case = work / row["fixture"]
        for label, cmd in commands.items():
            env = run.ENV if label != "arm64" else {**os.environ, **run.ENV}
            with (case / "source").open("rb") as src:
                proc = subprocess.run([*cmd, *row["args"]], stdin=src, cwd=case / "tree",
                                      capture_output=True, env=env, timeout=60)
            if result(proc) != expected[name]:
                raise ValueError(f"{name}: {label} disagrees with oracle")

    # Reproduce the old binary behavior exactly, including where rg differs.
    observed, count = set(), 0
    for flags, data in binary_inputs():
        (work / "input").write_bytes(data)
        for mode in ("-Fo", "-Foc", "-F --count-matches"):
            args = [*flags, *mode.split(), "fn ", "input"]
            outputs = {label: result(subprocess.run([*cmd, *args], capture_output=True,
                                                    cwd=work, timeout=10))
                       for label, cmd in commands.items()}
            if not outputs["before"] == outputs["after"] == outputs["arm64"]:
                raise ValueError(f"Oil binary regression for {args}")
            offset = str(data.find(b"\0"))
            if not flags and mode == "-Fo" and offset in exceptions:
                for label, peer in (("before", "oil"), ("rg", "rg")):
                    if outputs[label] != (0, exceptions[offset][peer].encode(), b""):
                        raise ValueError(f"changed {label} binary result at offset {offset}")
                observed.add(offset)
            elif outputs["before"] != outputs["rg"]:
                raise ValueError(f"unexpected rg disagreement for {args} at offset {offset}")
            count += 1
    if observed != set(exceptions) or count != 141:
        raise ValueError("incomplete binary replay")


def measure(work, tools, saved, expected, core):
    os.sched_setaffinity(0, {core})
    rows = saved["cases"]
    for row in rows.values():
        row["warmups_ns"], row["samples_ns"] = [], []
    for name, phase, labels in schedule(rows, saved["runs"]):
        row, trial = rows[name], {}
        for label in labels:
            flags = prior.RG_FLAGS if label == "rg" else []
            command = [tools[label], *flags, *row["args"]]
            ns, proc = run.invoke(work / row["fixture"], "ogrep", command)
            if result(proc) != expected[name]:
                raise ValueError(f"{name}: unexpected {label} result")
            trial[label] = ns
        row[phase].append(trial)
    for row in rows.values():
        row.update(summaries(row["samples_ns"]))
    saved["host"] = run.selfhost.host(core)
    saved["filesystem"] = subprocess.check_output(["stat", "-fc", "%T", work], text=True).strip()
    saved["build"]["rg"] = subprocess.check_output([tools["rg"], "--version"], text=True).strip()
    print(json.dumps(saved, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="verify saved evidence offline")
    mode.add_argument("--replay", action="store_true", help="rebuild and replay without timing")
    mode.add_argument("--measure", action="store_true", help="repeat native timings after replay")
    parser.add_argument("--core", type=int, default=14)
    parser.add_argument("--rg", type=Path, default=shutil.which("rg"))
    parser.add_argument("--suite", action="store_true", help="also run the pinned ogrep verification suite")
    args = parser.parse_args()
    pins = json.loads((HERE / "manifest.json").read_bytes())
    saved, inputs, expected = check(pins)
    if args.check:
        print("Verified 21 fixtures, outputs, execution order, paired summaries and README tables.")
        return
    emulator = shutil.which(os.environ.get("QEMU_AARCH64", "qemu-aarch64"))
    if not emulator or not args.rg:
        parser.error("supply QEMU_AARCH64 and the measured rg executable")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        tools = build(work, pins, saved["build"], args.rg.resolve(), emulator)
        replay(work, tools, emulator, saved["cases"], inputs, expected, pins["binary_stdout"])
        if args.suite:
            for cmd in ([tools["after"]], [emulator, tools["arm64"]]):
                subprocess.run([sys.executable, "-B", work / "after/bootstrap" / VERIFY, *cmd],
                               env={**os.environ, "RG": str(tools["rg"])}, check=True, stdout=sys.stderr)
        if args.measure:
            measure(work, tools, saved, expected, args.core)
        else:
            print("Rebuilt pinned images and replayed 21 cases plus 141 mixed/binary probes.")
            print("Confirmed the three saved ripgrep differences at NUL offsets 4102, 65544 and 262152.")


if __name__ == "__main__":
    main()
