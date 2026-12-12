"""Repeat the project-edits-next experiment for the two redirected build hashes."""

import argparse
import contextlib
import json
import os
import platform
import tempfile
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from bench.agent.regression import compare

previous = import_module("bench.agent.project-edits-next.run")
edits, graph = previous.edits, previous.graph
BASE = "0d56f999b622a965743b305270eedc120f4c09f0"
CPU = 16


def prepare():
    with patch.multiple(edits, PARENT=BASE, CPU=CPU):
        study = edits.prepare()
    scripts = study["scripts"]
    graph.equal(scripts["edited"]["oproject"], scripts["parent"]["oproject"], "clean driver")
    del study["shuffle"]
    study.update(shuffles=list(previous.SHUFFLES), rounds=previous.ROUNDS,
                 warmupsPerBlock=study.pop("warmups"),
                 schedule_sha256=graph.sample_digest(list(previous.schedule())))
    return study


def measure(cases, keys):
    host = edits.environment()
    host["load"] = []
    block = edits.measure

    def record():
        host["load"].append(dict(utc=datetime.now(timezone.utc).isoformat(),
                                 loadavg=list(os.getloadavg()), affinity=sorted(os.sched_getaffinity(0))))

    def timed_block(cases, keys):
        record()
        return block(cases, keys)

    # Record system load before each block and after the last, outside timing.
    with patch.object(edits, "measure", timed_block):
        samples = previous.measure(cases, keys)
    record()
    return samples, host


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", type=Path)
    mode.add_argument("--verify", type=Path)
    args = cli.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        cli.error("requires Linux x64")
    if args.collect:
        os.sched_setaffinity(0, {CPU})
    else:
        saved = json.loads(args.verify.read_bytes(), object_pairs_hook=compare.unique_keys)
    keys = {v: graph.Keys() for v in edits.DRIVERS}
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), patch.object(graph, "CPU", CPU):
        study = prepare()
        cases, evidence = previous.audit(keys)
        if args.collect:
            samples, host = measure(cases, keys)
        else:
            samples, host = saved["samples_ns"], saved["environment"]
    graph.equal([r["affinity"] for r in host["load"]], [[CPU]] * (1 + len(previous.SHUFFLES)), "affinity")
    data = dict(schema="oil.project-edits-followup.v1", study=study, environment=host, audit=evidence,
                identities={v: len(k.keys) for v, k in keys.items()}, samples_ns=samples,
                samples_sha256=graph.sample_digest(samples), summary=previous.summarize(samples))
    if args.collect:
        with args.collect.open("x") as out:
            json.dump(data, out, indent=1, allow_nan=False)
            out.write("\n")
    else:
        graph.equal(data.keys(), saved.keys(), "fields")
        for key in data:
            graph.equal(data[key], saved[key], key)
    print(f"Verified {len(previous.JOBS)} jobs, {previous.ROUNDS} rounds and {data['identities']} build keys.")


if __name__ == "__main__":
    main()
