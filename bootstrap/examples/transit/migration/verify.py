#!/usr/bin/env python3
"""Exercise an interrupted migration, exact rollback and all Crossing clients."""
import argparse
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from migrate import (BOOT, FLAGS, HOST, SEED, TOOLS, TRANSIT, build, change, digest, plan, populate,
                     require, run, save, sha, wire)
from clients import editor, platforms
from traces import LEGACY, TRACE, cases

# Intercept one real publication rename in an isolated process. There is no
# failure switch in the materializer or the journal.
INTERRUPT = """
import os, runpy, signal, sys
from pathlib import Path
replace = os.replace
def stop(src, dst):
    replace(src, dst)
    if Path(src).name == "stage" and Path(dst).name == "sim.oil":
        os.kill(os.getpid(), signal.SIGKILL)
os.replace = stop
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def tree(project):
    return {str(p.relative_to(project)): (p.stat().st_mode, sha(p) if p.is_file() else None)
            for p in project.rglob("*")}


def interrupt(out, original):
    project = out / "project"
    cmd = [sys.executable, "-IB", "-c", INTERRUPT, HERE / "migrate.py", "--apply", out]
    proc = subprocess.run(cmd, capture_output=True, timeout=90)
    require(proc.returncode == -signal.SIGKILL and (project / ".omigrate/pending").exists(),
            ("expected interrupted publication", proc.returncode, proc.stderr[:1000]))
    partial = tree(project)
    changed = [p for p in original if original[p] != partial[p]]
    require(sorted(changed) == ["core/sim.oil", "events/events.oil"], "wrong interruption point")
    recover = [TOOLS / "omigrate/omigrate", "recover", project]
    restored = json.loads(run(*recover))["restored"]
    require(sorted(changed) == restored and tree(project) == original, "incomplete recovery")
    require(not json.loads(run(*recover))["restored"] and tree(project) == original, "recovery not idempotent")
    return restored


def cached(out, work, label, state):
    """Run BUILD-3 across the real layout change and rollback with a warm archive."""
    project = out / "project"
    snapshot = work / (label + ".snapshot")
    snapshot.write_bytes(run(work / "opack", "snapshot-locked", project, "--manifest-digest"))
    paths = [row["path"] for row in state["files"]]
    clean, hit = work / label, work / (label + "-cached")
    clean_map, hit_map = work / (label + ".map"), work / (label + "-cached.map")
    run(SEED, "build", *FLAGS, "--map", clean_map, *paths, "-o", clean, "--target", HOST, cwd=project)
    info = json.loads(run(work / "obuild", "build", "--cache-dir", work / "cache", "--snapshot", snapshot,
                          *FLAGS, "--map", hit_map, "-o", hit, "--target", HOST))
    require(sha(clean) == sha(hit) and sha(clean_map) == sha(hit_map), "obuild differs " + label)
    require(digest(run(hit, "replay", TRANSIT / "events/v1.bin")) == TRACE, "cached v1 trace " + label)
    return dict(image=sha(hit), map=sha(hit_map), reused=info["reused"], published=info["cache"]["published"])


def migration(out):
    project = populate(out)
    original = tree(project)
    tx = plan(out)
    require(tree(project) == original, "plan changed workspace")
    restored = interrupt(out, original)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        run(TOOLS / "opack/build.sh", work / "opack", HOST)
        run(TOOLS / "obuild/build.sh", work / "obuild")
        cache = dict(before=cached(out, work, "before", tx["before"]))
        receipt = change(out)
        save(out / "apply.json", receipt)
        candidate = tree(project)
        cache["after"] = cached(out, work, "after", tx["after"])
        cache["repeat"] = cached(out, work, "repeat", tx["after"])
        undo = change(out, reverse=True)
        save(out / "rollback.json", undo)
        require(tree(project) == original, "inverse did not restore all original bytes and modes")
        require(undo["after"] == receipt["before"] and undo["before"] == receipt["after"],
                "rollback snapshot mismatch")
        cache["rollback"] = cached(out, work, "rollback", tx["before"])
        for label, phase in (("before", "before"), ("after", "after"), ("repeat", "after"), ("rollback", "before")):
            require(cache[label]["image"] == tx["images"][phase], "wrong locked image " + label)
        require(not run(work / "rollback", "record", work / "v1.bin") and
                (work / "v1.bin").read_bytes() == LEGACY, "rolled-back writer changed legacy bytes")
        require(change(out) == receipt and tree(project) == candidate, "replay differs")
    return dict(apply=receipt, rollback=undo, restored=restored, cache=cache,
                invalidation=sha(out / "invalidation.json"), tests=tx["after"]["tests"],
                sourceTrees=[digest(wire(t)) for t in (original, candidate)], edits=len(tx["edits"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new output directory")
    parser.add_argument("--require-all", action="store_true", help="require QEMU and Wine execution")
    args = parser.parse_args()
    require(__debug__, "run without -O to enable server assertions")
    out = args.directory.resolve()
    out.mkdir()
    transaction = migration(out)
    manifest = build(out)
    traces = cases(out / "cases")
    targets = platforms(out, traces)
    if args.require_all:
        require(all(t["execution"] != "built only" for t in targets.values()), "missing QEMU or Wine")
    ui = editor(out)
    checks = [*HERE.glob("*.py"), HERE / "observe.oil", TRANSIT / "core/oracle.py",
              TRANSIT / "core/check-wasm.mjs", TRANSIT / "core/wasm.oil", TRANSIT / "server/test.py",
              TRANSIT / "editor/verify.py", TRANSIT / "editor/browser-test.js", TRANSIT / "editor/session.json"]
    report = dict(schema="oil.transit.migration.v1", migration=transaction, build=manifest,
                  cases=traces, platforms=targets, editor=ui, ok=True,
                  verification={str(p.relative_to(BOOT.parent)): sha(p) for p in checks})
    save(out / "report.json", report)
    print(out / "report.json")


if __name__ == "__main__":
    main()
