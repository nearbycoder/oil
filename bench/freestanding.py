"""Benchmark the self-hosted Linux x64 tools against native and pinned Blood commands.

Run python3 bench/freestanding.py --fetch-blood --core 6 --runs 31
or add --case count --case dense for a shorter diagnostic run.
Use --check study.json to rebuild and verify a saved run offline.
Add --against bench/results/commands.json to verify a like-for-like comparison.
"""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__:
    from . import run
else:
    import run

BOOT = run.ROOT / "bootstrap"
TARGET = "linux-x64"
# Declaration order matters. Paths and their hashes are relative to bootstrap/.
SOURCES = {
    "ogrep": [
        "lib/utf8/codec.oil",
        "lib/utf8/packed.oil",
        "lib/utf8/unicode/fold_data.oil",
        "lib/utf8/unicode/classify.oil",
        "lib/utf8/unicode/category.oil",
        "tools/ogrep/options.oil",
        "tools/ogrep/regex.oil",
        "tools/ogrep/search.oil",
        "tools/ogrep/decode.oil",
        "tools/ogrep/multiline.oil",
        "tools/ogrep/main.oil",
        "tools/ogrep/paths.oil",
        "tools/ogrep/entry.oil",
    ],
    "ofd": [
        "lib/time/calendar.oil",
        "lib/time/arithmetic.oil",
        "lib/time/parse.oil",
        "lib/utf8/codec.oil",
        "lib/utf8/unicode/fold_data.oil",
        "lib/utf8/unicode/classify.oil",
        "tools/ofd/options.oil",
        "tools/ofd/filter.oil",
        "tools/ofd/walk.oil",
        "tools/ofd/main.oil",
    ],
    "odu": [
        "lib/time/calendar.oil",
        "tools/odu/inodes.oil",
        "tools/odu/zone.oil",
        "tools/odu/walk.oil",
    ],
    "ojq": [
        "lib/ascii.oil",
        "lib/utf8/unicode/category.oil",
        "lib/utf8/unicode/classify.oil",
        "lib/utf8/unicode/fold_data.oil",
        "tools/oawk/number.oil",
        "tools/ojq/scan.oil",
        "tools/ojq/read.oil",
        "tools/ojq/output.oil",
        "tools/ojq/query.oil",
        "tools/ojq/contracts.oil",
        "tools/ojq/builtins.oil",
        "tools/ojq/regex.oil",
        "tools/ojq/stream.oil",
        "tools/ojq/expression.oil",
        "tools/ojq/main.oil",
    ],
    "oawk": [
        "tools/oawk/number.oil",
        "tools/oawk/regex.oil",
        "tools/oawk/records.oil",
        "tools/oawk/engine.oil",
        "tools/oawk/main.oil",
    ],
}


def cases_for(names):
    if names is None:
        return run.CASES.copy()
    selected = set(names)
    if not selected or len(selected) != len(names) or not selected <= run.CASES.keys():
        raise ValueError("expected distinct workload names from the CLI suite")
    return {name: task for name, task in run.CASES.items() if name in selected}


def participants(cases):
    return {"o" + blood[1:]: native for native, blood, *_ in cases.values()}


def build_tools(work, lab, programs, *, source_lists=SOURCES):
    # Compile immutable copies of exactly the inputs whose hashes we publish.
    def copy_source(path):
        data = (BOOT / path).read_bytes()
        dest = work / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return run.sha(data)

    seed = f"seeds/oil-{TARGET}"
    digest = copy_source(seed)
    checksums = [line.split() for line in (BOOT / "SHA256SUMS").read_text().splitlines()]
    if [sha for sha, name in checksums if name == seed] != [digest]:
        raise ValueError(f"bootstrap checksum mismatch for {seed}")
    (work / seed).chmod(0o755)
    source_hash = copy_source("oil.oil")
    compiler = work / "oil"
    subprocess.run(
        [work / seed, "build", work / "oil.oil", "-o", compiler],
        env={},
        check=True,
        timeout=60,
    )
    if run.sha(compiler.read_bytes()) != digest:
        raise ValueError("bootstrap/oil.oil did not reproduce the checked seed")

    sources = {}
    for program in programs:
        sources[program] = {path: copy_source(path) for path in source_lists[program]}
        subprocess.run(
            [compiler, "build", *sources[program], "-o", lab / program],
            env={},
            cwd=work,
            check=True,
            timeout=60,
        )
    subprocess.run(
        [
            sys.executable,
            BOOT / "tests/targets/check_elf.py",
            TARGET,
            compiler,
            *(lab / p for p in programs),
        ],
        check=True,
    )
    return {
        "compiler_sha256": digest,
        "compiler_source_sha256": source_hash,
        "sources": sources,
    }


def measure(lab, cases, runs, core):
    # Keep the same mounts and clean environment as the general CLI suite.
    for name in ("run.py", "freestanding.py", "blood-linux-x86_64.json"):
        shutil.copyfile(run.HERE / name, lab / name)
    jail = [
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--clearenv",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--setenv",
        "LC_ALL",
        "C",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--ro-bind",
        lab,
        "/lab",
        "--chdir",
        "/lab/tree",
    ]
    for lib in ("/lib", "/lib64"):
        if Path(lib).exists():
            jail.extend(["--ro-bind", lib, lib])
    try:
        output = subprocess.check_output(
            [
                *jail,
                "/usr/bin/python3",
                "-B",
                "/lab/freestanding.py",
                "--inside",
                str(runs),
                str(core),
                *cases,
            ],
            stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as error:
        reason = error.stderr.decode(errors="replace").strip()
        raise RuntimeError(f"measurement failed (exit {error.returncode}): {reason}") from error
    results = json.loads(output)
    validate(lab, cases, runs, results)
    return results


def validate(lab, cases, runs, results, *, replay=False):
    """Reject incomplete data, changed arguments, or impossible measurements."""
    if __package__:
        from . import gaps
    else:
        import gaps

    if not isinstance(results, dict) or results.keys() != cases.keys():
        raise ValueError("workload selection mismatch")
    for task, (native, blood, flags, _) in cases.items():
        row = results[task]
        if not replay:
            expected = (lab / f"{task}.expected").read_bytes()
            if (row["sha256"], row["output_bytes"]) != (run.sha(expected), len(expected)):
                raise ValueError(f"{task}: unexpected output identity")
        tools = row["tools"]
        if not isinstance(tools, dict) or tools.keys() != {"oil", native, blood}:
            raise ValueError(f"{task}: missing or extra participant")
        for key, tool in tools.items():
            label = f"{task}/{key}"
            gaps.check_tool(tool, runs, label)
            program = "o" + blood[1:] if key == "oil" else key
            extra = ["-j", "1"] if key == "bdu" else []
            if tool["command"] != [f"/lab/{program}", *extra, *flags]:
                raise ValueError(f"{label}: changed command")
            if replay and key != "oil":
                continue  # No downloads. Check peers against the optional CLI reference below.
            image = (lab / program).read_bytes()
            identity = (tool["executable_sha256"], tool["executable_bytes"])
            if identity != (run.sha(image), len(image)):
                raise ValueError(f"{label}: changed executable")


def compare_reference(study, reference):
    """Require the same experiment except for the Oil implementation."""
    if __package__:
        from . import gaps
    else:
        import gaps

    before = gaps.check_environment(reference, "CLI reference")
    gaps.check_results(reference, "CLI reference")
    meta = study["environment"]
    if study["results"].keys() != reference["results"].keys():
        raise ValueError("a full CLI comparison requires every workload")
    for field in ("cpu", "platform", "core", "files", "inputs", "columns", "runs", "warmups"):
        if meta[field] != before[field]:
            raise ValueError(f"CLI reference has incompatible {field}")
    for name, row in study["results"].items():
        prior = reference["results"][name]
        for field in ("sha256", "output_bytes"):
            if row[field] != prior[field]:
                raise ValueError(f"{name}: output differs from CLI reference")
        for key, tool in row["tools"].items():
            other = prior["tools"][key]
            if tool["command"] != other["command"]:
                raise ValueError(f"{name}/{key}: command differs from CLI reference")
            if key != "oil":
                if meta["versions"][key] != before["versions"][key]:
                    raise ValueError(f"{key}: version differs from CLI reference")
                for field in ("executable_sha256", "executable_bytes"):
                    if tool[field] != other[field]:
                        raise ValueError(f"{name}/{key}: executable differs from CLI reference")


def check_record(study, reference=None):
    meta = study["environment"]
    if meta["suite"] != "freestanding":
        raise ValueError("expected a freestanding study")
    if meta["columns"] != ["wall_ms", "cpu_ms", "peak_rss_KiB"] or meta["warmups"] != 2:
        raise ValueError("unexpected measurement columns or warmups")
    if type(meta["runs"]) is not int or meta["runs"] < 1:
        raise ValueError("invalid run count")
    cases = cases_for(list(study["results"]))
    programs = participants(cases)
    for _, blood, *_ in cases.values():
        if meta["versions"][blood] != run.PINS[blood]["version"]:
            raise ValueError(f"{blood}: unexpected pinned version")
    with tempfile.TemporaryDirectory(prefix="oil-free-check-") as tmp:
        work = Path(tmp)
        lab = work / "lab"
        lab.mkdir()
        for key, value in build_tools(work, lab, programs).items():
            if value != meta[key]:
                raise ValueError(f"recorded {key} does not match the current bootstrap tree")
        validate(lab, cases, meta["runs"], study["results"], replay=True)
    if reference is not None:
        compare_reference(study, reference)


def benchmark(args):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("pinned Blood comparisons require Linux x86-64")
    cores = os.sched_getaffinity(0)
    core = args.core if args.core is not None else min(cores)
    if core not in cores or args.runs < 1:
        raise ValueError("choose an available CPU and a positive run count")
    cases = cases_for(args.case)
    programs = participants(cases)
    with tempfile.TemporaryDirectory(prefix="oil-free-") as tmp:
        work = Path(tmp)
        lab = work / "lab"
        lab.mkdir()
        build = build_tools(work, lab, programs)
        subprocess.run(["clang", "-O2", run.HERE / "meter.c", "-o", lab / "meter"], check=True)
        versions = {"oil": f"bootstrap {TARGET} {build['compiler_sha256'][:12]}"}
        clang = subprocess.check_output(["clang", "--version"], text=True)
        versions["clang"] = clang.splitlines()[0]
        for ref in programs.values():
            native = shutil.which(ref)
            if not native:
                raise RuntimeError(f"{ref} is required")
            shutil.copy(native, lab / ref)
            versions[ref] = subprocess.check_output(
                [lab / ref, "--version"], text=True
            ).splitlines()[0]
        run.install_blood(lab)
        versions.update({name: pin["version"] for name, pin in run.PINS.items()})
        run.fixtures(lab)
        inputs = {}
        for file in ("source", "dense-source", "csv", "events", "tabular"):
            data = (lab / file).read_bytes()
            inputs[file] = {"bytes": len(data), "sha256": run.sha(data)}
        environment = {
            "suite": "freestanding",
            "platform": platform.platform(),
            "core": core,
            "cpu": next(
                line.split(": ", 1)[-1]
                for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")
            ),
            "runs": args.runs,
            "warmups": 2,
            "columns": ["wall_ms", "cpu_ms", "peak_rss_KiB"],
            "versions": versions,
            **build,
            "inputs": inputs,
            "files": 16384,
        }
        return {"environment": environment, "results": measure(lab, cases, args.runs, core)}


if __name__ == "__main__":
    if sys.argv[1:2] == ["--inside"]:
        # Restrict only this isolated process. Reuse all output checks,
        # normalization, fixed shuffle order, CPU affinity and timing code.
        run.CASES = cases_for(sys.argv[4:])
        run.measure(int(sys.argv[2]), True, int(sys.argv[3]), True)
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument(
            "--fetch-blood",
            action="store_true",
            help="fetch and verify the pinned Linux x64 Blood tools",
        )
        mode.add_argument(
            "--check", type=Path, help="verify a saved run and rebuild Oil tools offline"
        )
        parser.add_argument("--against", type=Path, help="also compare with a full general CLI run")
        parser.add_argument(
            "--case",
            action="append",
            choices=list(run.CASES),
            help="limit to a workload, repeat for multiple workloads",
        )
        parser.add_argument("--runs", type=int)
        parser.add_argument("--core", type=int)
        args = parser.parse_args()
        try:
            if args.check:
                if args.case or args.runs is not None or args.core is not None:
                    parser.error("--case, --runs and --core apply only to a new measurement")
                record = json.loads(args.check.read_text())
                reference = json.loads(args.against.read_text()) if args.against else None
                check_record(record, reference)
                print(f"Verified {len(record['results'])} freestanding workloads")
            else:
                if args.against:
                    parser.error("--against requires --check")
                if args.runs is None:
                    args.runs = 31
                print(json.dumps(benchmark(args), indent=2, allow_nan=False))
        except (
            OSError,
            ValueError,
            RuntimeError,
            KeyError,
            TypeError,
            subprocess.SubprocessError,
        ) as error:
            parser.error(str(error))
