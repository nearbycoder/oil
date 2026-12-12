"""Run the verified plan inside the read-only benchmark namespace."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


def normalize(task, output):
    if task in ("find", "allfiles"):
        # Only enumeration order is free. Preserve multiplicity and the final LF.
        if not output.endswith(b"\n"):
            raise ValueError(f"{task}: incomplete listing")
        return b"\n".join(sorted(output[:-1].split(b"\n"))) + b"\n"
    return output


def invoke(task, case, side, expected=None):
    command = case["commands"][side]
    source = "/lab/" + case["stdin"] if case["stdin"] else "/dev/null"
    with open(source, "rb") as stdin:
        if expected is not None:
            proc = subprocess.run(command, stdin=stdin, capture_output=True, timeout=60)
            got = normalize(task, proc.stdout)
            if proc.returncode or proc.stderr or got != expected:
                raise ValueError(f"{task}/{side}: parity failed, exit {proc.returncode}, "
                                 f"stderr {proc.stderr[:100]!r}, stdout {proc.stdout[:100]!r}")
            return sha256(got).hexdigest()
        # The stock meter fails on nonzero or signalled exit. Reject extra stderr.
        proc = subprocess.run(["/lab/meter", *command], stdin=stdin, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, check=True, timeout=60)
    if not re.fullmatch(rb"[0-9]+\.[0-9]{4} [0-9]+\.[0-9]{4} [0-9]+\n", proc.stderr):
        raise ValueError(f"{task}/{side}: unexpected meter output {proc.stderr[:120]!r}")
    wall, cpu, rss = proc.stderr.split()
    return [int(x.replace(b".", b"")) * 100 for x in (wall, cpu)] + [int(rss)]


def parity(cases):
    outputs = {}
    for task, case in cases.items():
        expected = Path(f"/lab/{task}.expected").read_bytes()
        outputs[task] = {side: invoke(task, case, side, expected) for side in case["commands"]}
    return outputs


def stamp():
    return {"unix_ns": time.time_ns(), "loadavg": os.getloadavg()}


def main():
    core, cases, schedule = json.load(sys.stdin)
    os.sched_setaffinity(0, {core})
    record = {"affinity": sorted(os.sched_getaffinity(0)), "preflight": parity(cases)}
    rounds = []
    for order in schedule:
        row = stamp()
        row["trials"] = [[task, sides, *(invoke(task, cases[task], side) for side in sides)]
                         for task, sides in order]
        rounds.append(row)
    record.update(rounds=rounds, end=stamp(), postflight=parity(cases))
    json.dump(record, sys.stdout)


if __name__ == "__main__":
    main()
