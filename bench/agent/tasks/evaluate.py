"""Stage public Oil tasks or score one bundle of five saved first drafts."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import resource
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PUBLIC = HERE / "public"
PRIVATE = HERE / "private"
SEEDS = HERE.parents[2] / "bootstrap/seeds"
TIMEOUT = 5


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify_suite():
    files = [HERE / "evaluate.py", *PUBLIC.rglob("*"), *PRIVATE.rglob("*")]
    manifest = "".join(f"{digest(p.read_bytes())}  {p.relative_to(HERE)}\n"
                       for p in sorted(files) if p.is_file())
    if manifest != (HERE / "SHA256SUMS").read_text():
        raise ValueError("authoring suite differs from the frozen manifest")
    return digest(manifest.encode())


def stage(name, directory):
    shutil.copytree(PUBLIC / name, directory)
    shutil.copy(PUBLIC / "INSTRUCTIONS.md", directory)
    if name in ("batches", "parcel", "stamp"):
        shutil.copy(PUBLIC / "numbers.oil", directory)


def export(names, destination):
    destination.mkdir()
    for name in names:
        stage(name, destination / name)


def limit_output():
    resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))


def run(directory, argv, data=b"", timeout=TIMEOUT):
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.run(argv, input=data, cwd=directory, stdout=out, stderr=err,
                                 timeout=timeout, preexec_fn=limit_output)
        out.seek(0)
        err.seek(0)
        return process.returncode, out.read(), err.read()


def grade(name, cases, source, compiler, timeout=TIMEOUT):
    row = {"firstCheck": False, "firstBehavior": False, "passedCases": 0,
           "totalCases": len(cases) * (2 if name == "parcel" else 1)}
    if source.is_symlink() or not source.is_file():
        return dict(row, failure="missing")
    data = source.read_bytes()
    row["draftSha256"] = digest(data)
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch) / name
        stage(name, work)
        (work / "solution.oil").write_bytes(data)
        phase = "check"
        try:
            status, out, _ = run(work, [*compiler, "check", "--json", "main.oil"])
            if status or json.loads(out).get("ok") is not True:
                return dict(row, failure=phase, status=status)
            row["firstCheck"] = True
            layouts = ("app", "reordered") if name == "parcel" else ("app",)
            for app in layouts:
                if app == "reordered":
                    shutil.copy(PRIVATE / "schema.oil", work)
                phase = "build"
                status, _, _ = run(work, [*compiler, "build", "main.oil", "-o", app])
                if status:
                    return dict(row, failure=phase, status=status)
                phase = "run"
                for case in cases:
                    stdin = bytes.fromhex(case.get("stdinHex", ""))
                    argv = [*compiler[:-1], "./" + app, *case.get("args", [])]
                    actual = run(work, argv, stdin, timeout)
                    expected = (case.get("status", 0), case["stdout"].encode(),
                                case.get("stderr", "").encode())
                    mismatch = [k for k, a, b in zip(("status", "stdout", "stderr"),
                                                     actual, expected) if a != b]
                    if mismatch:
                        return dict(row, failure=phase, mismatch=mismatch)
                    row["passedCases"] += 1
        except subprocess.TimeoutExpired:
            return dict(row, failure=phase, timeout=True)
    return dict(row, firstBehavior=True)


def evaluate(cases, drafts, compiler):
    rows = {name: grade(name, tests, drafts / name / "solution.oil", compiler)
            for name, tests in cases.items()}
    checks = sum(r["firstCheck"] for r in rows.values())
    successes = sum(r["firstBehavior"] for r in rows.values())
    return {"tasks": rows, "totals": {"attempts": len(rows), "firstCheck": checks,
            "firstBehavior": successes, "falsePositives": checks - successes}}


def self_test(cases, compiler):
    with tempfile.TemporaryDirectory() as scratch:
        bundle = Path(scratch) / "drafts"
        export(cases, bundle)
        paths = {n: bundle / n / "solution.oil" for n in cases}
        for name, path in paths.items():
            shutil.copy(PRIVATE / "answers" / (name + ".oil"), path)
        good = evaluate(cases, bundle, compiler)
        if good["totals"] != dict(attempts=5, firstCheck=5, firstBehavior=5, falsePositives=0):
            raise ValueError(good)

        # Each mutant checks. The parcel fix even works under the public layout.
        mutants = {
            "batches": ("sat_add(sat_sub(items, 1) / capacity, 1)", "items / capacity"),
            "slug": ("n <= 16", "n < 16"),
            "parcel": ("width: width, height: height, depth: depth, fragile: fragile",
                       "depth, width, height, fragile"),
            "stamp": ("err(12)", "let partial = try slice_put(dest, 0, kind); err(12)"),
            "frames": ("process_exit(3)", "process_exit(0)"),
        }
        for name, (before, after) in mutants.items():
            path = paths[name]
            path.write_text(path.read_text().replace(before, after))
        bad = evaluate(cases, bundle, compiler)
        if (bad["totals"] != dict(attempts=5, firstCheck=5, firstBehavior=0, falsePositives=5)
                or any(r["failure"] != "run" for r in bad["tasks"].values())
                or bad["tasks"]["parcel"]["passedCases"] != len(cases["parcel"])
                or bad["tasks"]["frames"]["mismatch"] != ["status"]):
            raise ValueError(bad)

        paths["slug"].write_text("fn broken(")
        paths["frames"].write_text("fn count_frames() -> unit { while true {} }")
        failed = grade("slug", cases["slug"], paths["slug"], compiler)
        loop = grade("frames", cases["frames"], paths["frames"], compiler, timeout=0.25)
        if failed["failure"] != "check" or loop["failure"] != "run" or not loop["timeout"]:
            raise ValueError((failed, loop))
        return {"reference": good["totals"], "mutants": bad["totals"],
                "casesVerified": sum(r["passedCases"] for r in good["tasks"].values()),
                "syntaxRejected": True, "loopStopped": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("drafts", nargs="?", type=Path)
    mode.add_argument("--export", type=Path, metavar="NEW_DIR")
    mode.add_argument("--self-test", action="store_true")
    parser.add_argument("--seed", type=Path)
    parser.add_argument("--emulator")
    args = parser.parse_args()
    suite = verify_suite()
    cases = json.loads((PRIVATE / "cases.json").read_text())
    if args.export:
        export(cases, args.export)
        return
    cpu = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine())
    seed = (args.seed or SEEDS / f"oil-linux-{cpu}").resolve(strict=True)
    compiler = [seed]
    if args.emulator:
        emulator = shutil.which(args.emulator)
        if not emulator:
            parser.error("emulator not found")
        compiler.insert(0, Path(emulator).absolute())
    report = {"schema": "oil.authoring.v1", "suiteSha256": suite,
              "seedSha256": digest(seed.read_bytes()), "emulator": args.emulator}
    if args.self_test:
        report["selfTest"] = self_test(cases, compiler)
    else:
        report.update(evaluate(cases, args.drafts, compiler))
    print(json.dumps(report, indent=2))
    if args.drafts and report["totals"]["firstBehavior"] != len(cases):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
