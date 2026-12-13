"""Run the plan inside the read-only namespace. Only stdout gets a writable memfd."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

LAB = Path("/lab")


def normalized(data, unordered):
    if unordered and data:
        if not data.endswith(b"\n"):
            raise ValueError("incomplete path line")
        return b"\n".join(sorted(data[:-1].split(b"\n"))) + b"\n"
    return data


def invoke(task, case, side, expected, timed=False):
    command = case["commands"][side]
    source = LAB / case["input"]
    cwd = source if case["unordered"] else LAB / "tree"
    with open(os.devnull if case["unordered"] else source, "rb") as stdin, \
            os.fdopen(os.memfd_create("stdout"), "w+b") as sink:
        proc = subprocess.run((["/lab/meter"] if timed else []) + command,
                              cwd=cwd, stdin=stdin, stdout=sink, stderr=subprocess.PIPE, timeout=60)
        sink.seek(0)
        data = normalized(sink.read(), case["unordered"])
    want = case["expected"][side]
    if proc.returncode != want["exit"] or data != expected:
        raise ValueError(f"{task}/{side}: exit {proc.returncode}, stdout {data[:120]!r}, "
                         f"stderr {proc.stderr[:120]!r}")
    digest = hashlib.sha256(data).hexdigest()
    if timed:
        # The stock meter returns 0 only for a normal exit of 0.
        if not re.fullmatch(rb"[0-9]+\.[0-9]{4} [0-9]+\.[0-9]{4} [0-9]+\n", proc.stderr):
            raise ValueError(f"{task}/{side}: unexpected stderr {proc.stderr[:120]!r}")
        wall, cpu, rss = proc.stderr.split()
        return [int(wall.replace(b".", b"")) * 100, int(cpu.replace(b".", b"")) * 100,
                int(rss), proc.returncode, digest]
    if bool(proc.stderr) != want["diagnostic"]:
        raise ValueError(f"{task}/{side}: unexpected diagnostic {proc.stderr[:120]!r}")
    return dict(exit=proc.returncode, stderr=proc.stderr.decode(), stdout=digest)


def stamp():
    return dict(unix_ns=time.time_ns(), loadavg=os.getloadavg())


def main():
    core, cases, schedule = json.load(sys.stdin)
    os.sched_setaffinity(0, {core})
    expected = {(name, side): (LAB / f"{name}.{side}.expected").read_bytes()
                for name in cases for side in "RSBNO"}

    def parity():
        # Finish all strict release and scalar checks before exercising optimized Oil.
        return {side: {name: invoke(name, case, side, expected[name, side])
                       for name, case in cases.items()} for side in "RSBNO"}

    result = dict(affinity=sorted(os.sched_getaffinity(0)), preflight=parity(), rounds=[])
    for order in schedule:
        row = stamp()
        row["trials"] = [[name, sides, *(invoke(name, cases[name], s, expected[name, s], True)
                                        for s in sides)] for name, sides in order]
        result["rounds"].append(row)
    result.update(end=stamp(), postflight=parity())
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
