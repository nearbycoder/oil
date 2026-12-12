"""Compare the last project driver with direct artifact measurements on CPU 14."""

import argparse
import contextlib
import json
import os
import platform
import tempfile
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from bench.agent.regression import compare

previous = import_module("bench.agent.project-edits-driver.run")
design, edits, graph = previous.design, previous.edits, previous.graph
BASE = "3225f800b900f8427dd841cc2e76d352293bb70a"
CPU = 14


def prepare():
    with patch.multiple(previous, BASE=BASE, CPU=CPU):
        study = previous.prepare()
    scripts = study["scripts"]
    graph.equal(scripts["edited"]["cache.sh"], scripts["parent"]["cache.sh"], "cache script")
    return study


def pooled(samples, rejected):
    group = previous.pooled(samples, rejected)

    # Clean builds measure their image too. Compare the change in the
    # first-request penalty within each round, keeping both clean controls.
    def penalties(version):
        values = []
        for job in design.JOBS:
            if ("/bad-" in job) == rejected:
                row = samples[job][version]
                values.extend(a - b for a, b in zip(row["changed"], row["clean"], strict=True))
        return values

    group["penalty_change"] = edits.paired(penalties("edited"), penalties("parent"))
    return group


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collect", type=Path)
    mode.add_argument("--verify", type=Path)
    args = cli.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        cli.error("requires Linux x64")
    if args.collect:
        os.sched_setaffinity(0, {CPU})
    else:
        saved = json.loads(args.verify.read_bytes(), object_pairs_hook=compare.unique_keys)
    keys = {v: graph.Keys() for v in edits.DRIVERS}
    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), patch.object(graph, "CPU", CPU):
        study = prepare()
        cases, evidence = design.audit(keys)
        if args.collect:
            samples, host = previous.followup.measure(cases, keys)
        else:
            samples, host = saved["samples_ns"], saved["environment"]
    graph.equal([r["affinity"] for r in host["load"]], [[CPU]] * (1 + len(design.SHUFFLES)), "affinity")
    data = dict(schema="oil.project-edits-tail.v1", study=study, environment=host, audit=evidence,
                identities={v: len(k.keys) for v, k in keys.items()}, samples_ns=samples,
                samples_sha256=graph.sample_digest(samples), summary=design.summarize(samples),
                valid=pooled(samples, False), rejected=pooled(samples, True))
    if args.collect:
        with args.collect.open("x") as out:
            json.dump(data, out, indent=1, allow_nan=False)
            out.write("\n")
    else:
        graph.equal(data.keys(), saved.keys(), "fields")
        for key in data:
            graph.equal(data[key], saved[key], key)
    print(f"Verified {len(design.JOBS)} jobs, {design.ROUNDS} rounds and {data['identities']} build keys.")


if __name__ == "__main__":
    main()
