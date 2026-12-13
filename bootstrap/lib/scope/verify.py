"""Run the FX-1 oracle and additional retained-descendant contracts on FX-2."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LIB = HERE.parent
BOOT = LIB.parent
FX1 = BOOT / "tests/resource-exits"
sys.path[:0] = [str(FX1), str(BOOT / "tests")]
from generics.verify import hosts
import oracle
from targets.check_elf import check_elf

FLAGS = ("--must-use", "--strict-borrows")
RETAINED = {"parent-first": "6 110", "failed-take": "5 3", "retained-return": "4 3"}

# Compile mistakes into temporary copies of the library. Each process must
# still exit normally and fail the trace comparison at exactly this event.
MUTATIONS = {
    "unjoined": (
        "parent-first", "let value = try task_join_scoped(s.group, cell(at));",
        """let value = try if depth(s) == 2 { task_cleanup(s.group, cell(at)) }
                    else { task_join_scoped(s.group, cell(at)) };""",
        "joined 2 6 125", "drop owner route 0"),
    "failed-release": (
        "failed-take", "task_alloc(s.group, task, words)",
        """let r = task_alloc(s.group, task, words);
        match r {
            ok(h) {}
            err(e) { match own_release(s.table, 0) { ok(n) {} err(code) {} } }
        };
        r""",
        "drop loan pin 0", "drop owner ? !4"),
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run(*command):
    p = subprocess.run(command, cwd=BOOT.parent, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=15)
    if p.returncode or p.stderr:
        raise ValueError(f"{command} exited {p.returncode}: {p.stdout!r} {p.stderr!r}")
    return p.stdout


def compile_oil(folder, label, runners, targets, sources):
    images = {}
    for host, runner in runners.items():
        compiler = [*runner, BOOT / "seeds" / f"oil-{host}"]
        report = json.loads(run(*compiler, "check", "--json", "--all", *FLAGS, *sources))
        if report["schema"] != "oil.check.v1" or not report["ok"] or report["diagnostics"]:
            raise ValueError(report)
        for target in targets:
            image = folder / f"{label}-{host}-{target}"
            mapping = image.with_suffix(".map")
            run(*compiler, "build", *FLAGS, "--map", mapping, *sources,
                "-o", image, "--target", target)
            check_elf(image.read_bytes(), target)
            first = images.setdefault(target, image)
            if not mapping.stat().st_size or first.read_bytes() != image.read_bytes() or (
                    first.with_suffix(".map").read_bytes() != mapping.read_bytes()):
                raise ValueError(f"{label} image or map mismatch on {target}")
    return images


def instrument(folder, source, names):
    # Change only definitions. All release attempts pass through the same
    # hooks as FX-1. Only the additional three-level probe observes joins.
    text = source.read_text()
    for name, replacement in names.items():
        before = f"fn {name}("
        if text.count(before) != 1:
            raise ValueError(f"cannot instrument {name} in {source}")
        text = text.replace(before, f"fn {replacement}(")
    copy = folder / source.name
    copy.write_text(text)
    return copy


def build(folder, runners, targets):
    tasks = LIB / "tasks/tasks.oil"
    owner = LIB / "owned/owner.oil"
    drops = instrument(folder, owner, {"own_end": "observed_end", "own_release": "observed_release"})
    joins = instrument(folder, tasks, {"task_join": "observed_join"})
    common = [tasks, LIB / "owned/table.oil", owner, LIB / "tasks/scope.oil", HERE / "scope.oil"]
    tests = HERE / "tests"
    programs = {
        "lookup": [*common, HERE / "lookup.oil"],
        "contracts": [*common, LIB / "owned/tests/check.oil", tests / "contracts.oil"],
    }
    for name in ("transit", "retained"):
        suffix = [tests / "trace.oil", tests / f"{name}.oil"]
        if name == "transit":
            suffix.insert(0, LIB / "channel/channel.oil")
        programs[name] = [*common, *suffix]
        traced = [drops if p == owner else p for p in programs[name]] + [FX1 / "hooks.oil"]
        if name == "retained":
            traced[0] = joins
            traced.append(tests / "joins.oil")
        programs[name + "-traced"] = traced
    scope = HERE / "scope.oil"
    source = scope.read_text()
    for label, (_, old, new, _, _) in MUTATIONS.items():
        if source.count(old) != 1:
            raise ValueError(f"review {label} mutation")
        mutant = folder / f"{label}.oil"
        mutant.write_text(source.replace(old, new))
        programs[label] = [mutant if p == scope else p for p in programs["retained-traced"]]
    return {label: compile_oil(folder, label, runners, targets, sources)
            for label, sources in programs.items()}


def retained(command, mode, *, instrumented):
    # Full task state and payload, including a pre-existing success behind
    # a cancelled parent and a sleeping task absent from the completion list.
    end = RETAINED[mode]
    expected = ["take route", "take view", "take scratch", "take pin", "pending 3"]
    if mode == "parent-first":
        expected += ["head 1", "middle 3", "leaf 4"]
    if mode == "failed-take":
        expected.append("take extra !3")
    if instrumented:
        expected += ["drop loan pin 0", "joined 3 4 33" if mode == "parent-first" else "joined 3 6 125",
                     "drop owner scratch 0", "drop loan view 0", "joined 2 6 125",
                     "drop owner route 0", f"joined 1 {end}"]
    expected += [f"exit {end}", "live 0", "top 0", "pending 0", "head 0", "due !11",
                 "leaf !116", "middle !116", "parent !116"]
    output = run(*command, mode)
    oracle.check(expected, output)
    if run(*command, mode) != output:
        raise ValueError(f"nondeterministic {mode}")
    return output


def verify(folder, runners, targets):
    hashes = {path: value for value, path in
              (row.split() for row in (BOOT / "SHA256SUMS").read_text().splitlines())}
    seeds = {}
    for host in runners:
        path = f"seeds/oil-{host}"
        seeds[host] = digest(BOOT / path)
        if seeds[host] != hashes[path]:
            raise ValueError(f"seed hash mismatch for {path}")
        rebuilt = folder / f"compiler-{host}"
        run(*runners[host], BOOT / path, "build", *FLAGS, BOOT / "oil.oil",
            "-o", rebuilt, "--target", host)
        if digest(rebuilt) != seeds[host]:
            raise ValueError(f"self-rebuild differs for {path}")
    programs = build(folder, runners, targets)
    traces = {}
    for target, runner in runners.items():
        if run(*runner, programs["contracts"][target]) != b"":
            raise ValueError("unexpected contract output")
        if run(*runner, programs["lookup"][target]) != b"value 42\nerror 5\npending 0\n":
            raise ValueError("unexpected example output")
        for name in [*oracle.CASES, *RETAINED]:
            probe, replay = ("transit", oracle.replay) if name in oracle.CASES else ("retained", retained)
            try:
                plain = replay([*runner, programs[probe][target]], name, instrumented=False)
                traced = replay([*runner, programs[probe + "-traced"][target]], name, instrumented=True)
            except ValueError as error:
                raise ValueError(f"{target} {name}: {error}") from error
            rows = traced.decode("ascii").splitlines()
            if plain.decode("ascii").splitlines() != [r for r in rows if not r.startswith(("drop ", "joined "))]:
                raise ValueError(f"{target} {name} hooks changed public behavior")
            if traces.setdefault(name, rows) != rows:
                raise ValueError(f"{target} {name} differed across targets")
        for label, (mode, _, _, want, got) in MUTATIONS.items():
            try:
                retained([*runner, programs[label][target]], mode, instrumented=True)
            except oracle.Mismatch as error:
                if (error.want, error.got) != (want, got):
                    raise ValueError(f"{target} {label} wrong rejection: {error}") from error
            else:
                raise ValueError(f"{target} {label} was not detected")
        print(f"{target} passed contracts and lookup, detected {len(MUTATIONS)} mutations, "
              f"replayed {len(oracle.CASES)} FX-1 and {len(RETAINED)} retained-task exits "
              "twice with and without hooks")
    return {
        "schema": "oil.scope.v1", "compilerSha256": seeds, "flags": FLAGS,
        "compilerSourceSha256": digest(BOOT / "oil.oil"),
        "targets": {t: {"execution": ("qemu" if runners[t] else "native") if t in runners else "build-only",
                        "imageSha256": {name: digest(images[t]) for name, images in programs.items()}}
                    for t in targets},
        "runsPerCasePerBuild": 2, "traces": traces, "mutationsDetected": list(MUTATIONS),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both compilers and executions")
    parser.add_argument("--trace", choices=[*oracle.CASES, *RETAINED])
    parser.add_argument("--report", type=Path, help="write traces and hashes to a new JSON file")
    args = parser.parse_args()
    runners, targets = hosts()
    if "linux-x64" not in targets:
        parser.error("requires Linux x64 or ARM64")
    if args.both and len(runners) != 2:
        parser.error("set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            report = verify(Path(tmp), runners, targets)
        if args.report:
            with args.report.open("x") as stream:
                json.dump(report, stream, indent=2)
                stream.write("\n")
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"{error}\n")
    if len(runners) == 2:
        print("Both seeds produced identical images and maps per target.")
    else:
        print("Built both targets. Use --both with QEMU to require guest execution.")
    if args.trace:
        print("\n".join(report["traces"][args.trace]))


if __name__ == "__main__":
    main()
