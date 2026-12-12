"""Pair the driver before and after copying the compiler and cached helpers together."""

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

followup = import_module("bench.agent.project-edits-followup.run")
design, edits, graph = followup.previous, followup.edits, followup.graph
BASE = "bdf6d0c09b83541b7ee120097f6f5c094950bade"
CPU = followup.CPU


def prepare():
    # Both scripts change. Keep the compiler, packager, fixtures and schedule
    # identical across drivers, including the order of each adjacent pair.
    with patch.multiple(edits, PARENT=BASE, CPU=CPU):
        study = edits.prepare()
    del study["shuffle"]
    study.update(shuffles=list(design.SHUFFLES), rounds=design.ROUNDS,
                 warmupsPerBlock=study.pop("warmups"),
                 schedule_sha256=graph.sample_digest(list(design.schedule())))
    return study


def pooled(samples, rejected):
    jobs = [j for j in design.JOBS if ("/bad-" in j) == rejected]
    rows = [(j, i, order[0]) for i, row in enumerate(design.schedule())
            for j, phase, order in row if j in jobs and phase == "changed"]

    def values(version, phase, selection):
        return [samples[j][version][phase][i] for j, i, _ in selection]

    def versus_parent(phase, selection):
        return edits.paired(values("edited", phase, selection), values("parent", phase, selection))

    return dict(
        edited_vs_parent={p: versus_parent(p, rows) for p in edits.PHASES},
        changed_vs_clean={v: edits.paired(values(v, "changed", rows), values(v, "clean", rows))
                          for v in edits.DRIVERS},
        changed_by_first={v: versus_parent("changed", [r for r in rows if r[2] == v])
                          for v in edits.DRIVERS},
        changed_by_block=[versus_parent("changed", [r for r in rows if r[1] // edits.ROUNDS == n])
                          for n in range(len(design.SHUFFLES))])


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
            samples, host = followup.measure(cases, keys)
        else:
            samples, host = saved["samples_ns"], saved["environment"]
    graph.equal([r["affinity"] for r in host["load"]], [[CPU]] * (1 + len(design.SHUFFLES)), "affinity")
    data = dict(schema="oil.project-edits-driver.v1", study=study, environment=host, audit=evidence,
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
