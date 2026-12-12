"""Run the stock Linux x64 suite once, using verified local Blood images."""

import argparse
import json
import os
import platform
import subprocess
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from bench import freestanding, run, series

REVISION = "7dd04cad7318c5789fb9fa8763a666827aab6c29"
CORE = 9
ROUNDS = 31
ARCHIVES = {
    "freestanding-arrays-1.json": "c8f88b2ebae6ba9bc347d972f5914b5c614bc2a2ec3c1eff89d08ea27bad112d",
    "freestanding-arrays-2.json": "6c6dfe49b738024f87dc23c9548373756c0c54e24631240b2b2b145ccb729a23",
}
COMPILER = "3b4fd45c4412cdeadc54c8695063f0b3d3ccc6ab52deddc7697a516ae3cb88bd"
COMPILER_SOURCE = "4ec9110103c8249566a40b2f14c1ea1ba134551013723219bad8af8d53b6cfe8"
ORDERED_SOURCES = "88530ecf1043f31d9ec3d0bfb38d2852cf12ad49f3d1fb8f54044528cb695baf"


def harness():
    names = ("run.py", "freestanding.py", "meter.c", "blood-linux-x86_64.json")
    return {name: run.sha((run.HERE / name).read_bytes()) for name in names}


def reference():
    archives = []
    for filename, expected in ARCHIVES.items():
        data = (series.RESULTS / "history" / filename).read_bytes()
        if run.sha(data) != expected:
            raise ValueError(f"changed archive {filename}")
        archives.append(json.loads(data))
    # Includes equality of all executable identities across runs and workloads.
    series.summarize(archives)
    return archives[0]


def verified_images(directory):
    archived = reference()
    images = {}
    for task, (_, name, *_) in run.CASES.items():
        if name in images:
            continue
        data = (directory / name).read_bytes()
        tool = archived["results"][task]["tools"][name]
        if (archived["environment"]["versions"][name] != run.PINS[name]["version"]
                or len(data) != tool["executable_bytes"]
                or run.sha(data) != tool["executable_sha256"]):
            raise ValueError(f"{name}: does not match the archived Blood executable")
        images[name] = data
    if images.keys() != run.PINS.keys():
        raise ValueError("incomplete Blood coverage")
    return images


def check_build(compiler, source, programs):
    # JSON insertion order preserves the compiler's ordered input files.
    digest = run.sha(json.dumps(programs, separators=(",", ":")).encode())
    if (compiler, source, digest) != (COMPILER, COMPILER_SOURCE, ORDERED_SOURCES):
        raise ValueError(f"expected compiler and ordered sources from {REVISION}")


def clock():
    return {"unix_ns": time.time_ns(), "loadavg": os.getloadavg()}


def collect(directory):
    boot = freestanding.BOOT
    check_build(run.sha((boot / "seeds/oil-linux-x64").read_bytes()),
                run.sha((boot / "oil.oil").read_bytes()),
                {name: {p: run.sha((boot / p).read_bytes()) for p in paths}
                 for name, paths in freestanding.SOURCES.items()})
    images = verified_images(directory)
    cpu = Path(f"/sys/devices/system/cpu/cpu{CORE}")
    context = {
        "revision": REVISION,
        "archives": ARCHIVES,
        "harness": harness(),
        "python": platform.python_version(),
        "bwrap": subprocess.check_output(["bwrap", "--version"], text=True).strip(),
        "filesystem": subprocess.check_output(
            ["stat", "-f", "-c", "%T", tempfile.gettempdir()], text=True).strip(),
        "logical_cpus": os.cpu_count(),
        "siblings": (cpu / "topology/thread_siblings_list").read_text().strip(),
        "governor": (cpu / "cpufreq/scaling_governor").read_text().strip(),
    }

    def install(lab):
        context["meter_sha256"] = run.sha((lab / "meter").read_bytes())
        for name, data in images.items():
            path = lab / name
            path.write_bytes(data)
            path.chmod(0o755)

    # Only replace fetching. Use the original builds, fixtures, isolation,
    # output checks, affinity, shuffle, timer and post-run validation.
    with patch.object(run, "install_blood", install):
        context["start"] = clock()
        study = freestanding.benchmark(argparse.Namespace(case=None, runs=ROUNDS, core=CORE))
        context["end"] = clock()
    study["collection"] = context
    return study


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood-dir", required=True, type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a fresh output path")
    record = collect(args.blood_dir)
    with args.output.open("x") as out:
        print(json.dumps(record, indent=2, allow_nan=False), file=out)


if __name__ == "__main__":
    main()
