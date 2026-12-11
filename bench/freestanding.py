"""Benchmark the self-hosted Linux x64 tools against native and pinned Blood commands.

Run python3 bench/freestanding.py --fetch-blood --core 6 --runs 31
or add --case count --case dense for a shorter diagnostic run.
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
    "ogrep": ["tools/ogrep/options.oil", "tools/ogrep/search.oil", "tools/ogrep/main.oil"],
    "ofd": [
        "tools/ofd/options.oil",
        "tools/ofd/filter.oil",
        "tools/ofd/walk.oil",
        "tools/ofd/main.oil",
    ],
    "odu": ["tools/odu/inodes.oil", "tools/odu/walk.oil"],
    "ojq": [
        "lib/ascii.oil",
        "tools/ojq/scan.oil",
        "tools/ojq/read.oil",
        "tools/ojq/output.oil",
        "tools/ojq/query.oil",
        "tools/ojq/main.oil",
    ],
    "oawk": ["tools/oawk/main.oil"],
}


def cases_for(names):
    if names is None:
        return run.CASES.copy()
    selected = set(names)
    if not selected or len(selected) != len(names) or not selected <= run.CASES.keys():
        raise ValueError("expected distinct workload names from the CLI suite")
    return {name: task for name, task in run.CASES.items() if name in selected}


def build_tools(work, lab, programs):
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
        sources[program] = {path: copy_source(path) for path in SOURCES[program]}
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


def validate(lab, cases, runs, results):
    """Reject incomplete data, changed arguments, or impossible measurements."""
    if __package__:
        from . import gaps
    else:
        import gaps

    if results.keys() != cases.keys():
        raise ValueError("workload selection mismatch")
    for task, (native, blood, flags, _) in cases.items():
        row = results[task]
        expected = (lab / f"{task}.expected").read_bytes()
        if row["sha256"] != run.sha(expected) or row["output_bytes"] != len(expected):
            raise ValueError(f"{task}: unexpected output identity")
        tools = row["tools"]
        if tools.keys() != {"oil", native, blood}:
            raise ValueError(f"{task}: missing or extra participant")
        for key, tool in tools.items():
            label = f"{task}/{key}"
            gaps.check_tool(tool, runs, label)
            program = "o" + blood[1:] if key == "oil" else key
            extra = ["-j", "1"] if key == "bdu" else []
            if tool["command"] != [f"/lab/{program}", *extra, *flags]:
                raise ValueError(f"{label}: changed command")
            image = (lab / program).read_bytes()
            identity = (tool["executable_sha256"], tool["executable_bytes"])
            if identity != (run.sha(image), len(image)):
                raise ValueError(f"{label}: changed executable")


def benchmark(args):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("pinned Blood comparisons require Linux x86-64")
    cores = os.sched_getaffinity(0)
    core = args.core if args.core is not None else min(cores)
    if core not in cores or args.runs < 1:
        raise ValueError("choose an available CPU and a positive run count")
    cases = cases_for(args.case)
    programs = {"o" + blood[1:]: native for native, blood, *_ in cases.values()}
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
        parser.add_argument(
            "--fetch-blood",
            action="store_true",
            required=True,
            help="fetch and verify the pinned Linux x64 Blood tools",
        )
        parser.add_argument(
            "--case",
            action="append",
            choices=list(run.CASES),
            help="limit to a workload, repeat for multiple workloads",
        )
        parser.add_argument("--runs", type=int, default=31)
        parser.add_argument("--core", type=int)
        try:
            print(json.dumps(benchmark(parser.parse_args()), indent=2, allow_nan=False))
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
            parser.error(str(error))
