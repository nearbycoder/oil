"""Build both Linux targets and exercise FX-1 with and without release hooks."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from generics.verify import hosts
from oracle import CASES, Mismatch, replay
from targets.check_elf import check_elf

FLAGS = ("--must-use", "--strict-borrows")
LIBS = ("tasks/tasks", "owned/table", "owned/owner", "tasks/scope", "channel/channel")


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"review instrumentation or mutation for {old!r}")
    return source.replace(old, new)


def inputs(folder, instrumented, mutation):
    files = {name: BOOT / "lib" / (name + ".oil") for name in LIBS}
    files["probe"] = HERE / "probe.oil"
    for name, path in files.items():
        source = path.read_text()
        changed = source
        if mutation and mutation[0] == name:
            changed = replace_once(changed, *mutation[1:])
        if instrumented and name == "owned/owner":
            for op in ("end", "release"):
                changed = replace_once(changed, f"fn own_{op}(", f"fn observed_{op}(")
        if changed != source:
            files[name] = folder / path.name
            files[name].write_text(changed)
    if instrumented:
        files["hooks"] = HERE / "hooks.oil"
    return list(files.values())


def compile_probes(folder, runners, targets, *, instrumented=True, mutation=None):
    folder.mkdir()
    sources = inputs(folder, instrumented, mutation)
    images = {}
    for host, runner in runners.items():
        def run(*args):
            p = subprocess.run([*runner, BOOT / "seeds" / f"oil-{host}", *args],
                               cwd=BOOT.parent, capture_output=True, timeout=30)
            if p.returncode or p.stderr:
                raise ValueError(f"{p.args} exited {p.returncode}\n{p.stdout!r}\n{p.stderr!r}")
            return p.stdout

        report = json.loads(run("check", "--json", "--all", *FLAGS, *sources))
        if report["schema"] != "oil.check.v1" or not report["ok"] or report["diagnostics"]:
            raise ValueError(report)
        for target in targets:
            exe = folder / f"{host}-{target}"
            source_map = exe.with_suffix(".map")
            run("build", *FLAGS, "--map", source_map, *sources, "-o", exe, "--target", target)
            image = exe.read_bytes()
            check_elf(image, target)
            first = images.setdefault(target, exe)
            if not source_map.stat().st_size or first.read_bytes() != image or (
                    first.with_suffix(".map").read_bytes() != source_map.read_bytes()):
                raise ValueError(f"{folder.name} {target} image or map mismatch")
    return images


# Change real Oil code. Each mutant must still build, exit zero and differ
# at the specified event. A crash or a mismatch elsewhere fails the test.
END = "own_end(table, entry & 9223372036854775807)"
MUTATIONS = {
    "leaked-owner": (
        "success", ("owned/owner", "_own_put(d, 0, 0);", ""),
        "counts inner 1 1 1 0 9 0 0 0", "counts inner 2 1 1 0 9 0 0 0"),
    "duplicate-end": (
        "early-return", ("tasks/scope", END,
                         f"let ended = {END}; match {END} {{ ok(n) {{}} err(e) {{}} }}; ended"),
        "drop owner scratch 0", "drop loan buffer !4"),
    "failed-release": (
        "no-storage", ("tasks/scope", "let owner = try own_alloc(_task_get(s, 2), words);",
                       """let issued = own_alloc(_task_get(s, 2), words);
    match issued {
        ok(n) {}
        err(e) { match own_release(_task_get(s, 2), 0) { ok(n) {} err(code) {} } }
    };
    let owner = try issued;"""),
        "counts exit 1 2 2 2 9 1 1 0", "drop owner ? !4"),
    "hidden-reservation": (
        "no-storage", ("tasks/scope", "let owner = try own_alloc(_task_get(s, 2), words);",
                       """if words == 2 && _task_get(s, 3) == 3 {
        match own_alloc(_task_get(s, 2), 1) { ok(h) {} err(code) {} }
    };
    let owner = try own_alloc(_task_get(s, 2), words);"""),
        "take data", "take data !3"),
    "wrong-order": (
        "disconnect", ("tasks/scope", "wrap_sub(wrap_add(count, 4), i)",
                       "wrap_sub(wrap_add(count, 4), if count == 3 { wrap_add(i, 2) % 3 } else { i })"),
        "drop loan buffer 0", "drop loan stop 0"),
    "skipped-try": (
        "early-try", ("probe", "own_get(s.table, cell(2), stop)", "own_get(s.table, cell(2), 0)"),
        "finish !5", "receive 1"),
    "lost-timeout": (
        "deadline-tie", ("tasks/tasks", "task_cancel_all(g, 110)", "task_cancel_all(g, 125)"),
        "join 110", "join 125"),
    "wrong-error-type": (
        "timeout", ("probe", "TransitError.Timeout(done.value)", "TransitError.Cancelled(done.value)"),
        "timeout 110", "cancelled 110"),
    "queued-task": (
        "cancel", ("tasks/tasks", "wrap_sub(_task_get(g, 3), 1)", "_task_get(g, 3)"),
        "counts inner 1 1 1 0 9 1 1 0", "counts inner 1 1 2 0 9 1 1 0"),
    "retained-frame": (
        "timeout", ("probe", "channel_cancel(s.queue)", "channel_close(s.queue)"),
        "counts outer 0 0 0 0 !11 0 0 2", "counts outer 0 0 0 0 !11 1 1 1"),
    "saved-descriptor": (
        "descriptor-busy", ("probe", 'event("restore", stdin_restore());\n    // Prove',
                            'event("restore", ok(0));\n    // Prove'),
        "save 0", "save !16"),
}


def controls(folder, runners, targets):
    for label, (case, change, want, got) in MUTATIONS.items():
        images = compile_probes(folder / label, runners, targets, mutation=change)
        for target, runner in runners.items():
            try:
                replay([*runner, images[target]], case)
            except Mismatch as error:
                if (error.want, error.got) != (want, got):
                    raise ValueError(f"{target} {label} wrong rejection: {error}") from error
            else:
                raise ValueError(f"{target} {label} was not detected")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def verify(folder, runners, targets):
    hashes = {name: value for value, name in
              (line.split() for line in (BOOT / "SHA256SUMS").read_text().splitlines())}
    seeds = {}
    for host in runners:
        path = f"seeds/oil-{host}"
        seeds[host] = digest(BOOT / path)
        if seeds[host] != hashes[path]:
            raise ValueError(f"seed hash mismatch for {path}")
    plain = compile_probes(folder / "plain", runners, targets, instrumented=False)
    traced = compile_probes(folder / "traced", runners, targets)
    traces = {}
    for target, runner in runners.items():
        for name in CASES:
            try:
                baseline = replay([*runner, plain[target]], name, instrumented=False)
                output = replay([*runner, traced[target]], name)
            except ValueError as error:
                raise ValueError(f"{target} {name}: {error}") from error
            rows = output.decode("ascii").splitlines()
            if baseline.decode("ascii").splitlines() != [r for r in rows if not r.startswith("drop ")]:
                raise ValueError(f"{target} {name} instrumentation changed public behavior")
            if traces.setdefault(name, rows) != rows:
                raise ValueError(f"{target} {name} differed across targets")
        print(f"{target} passed {len(traces)} exits twice with and without release hooks")
    controls(folder, runners, targets)
    print(f"Detected all {len(MUTATIONS)} runtime mutations on {', '.join(runners)}")
    return {
        "schema": "oil.resource-exits.v1", "compilerSha256": seeds, "flags": FLAGS,
        "targets": {t: {"plainSha256": digest(plain[t]), "tracedSha256": digest(traced[t]),
                        "execution": ("qemu" if runners[t] else "native") if t in runners else "build-only"}
                    for t in targets},
        "runsPerCasePerBuild": 2, "traces": traces, "mutationsDetected": list(MUTATIONS),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both seeds and both executions")
    parser.add_argument("--report", type=Path, help="save traces and artifact hashes to a new JSON file")
    parser.add_argument("--trace", choices=CASES, help="also print this observed trace")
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
