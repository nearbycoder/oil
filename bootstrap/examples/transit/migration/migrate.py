#!/usr/bin/env python3
"""Materialize a locked Crossing workspace, transact once and build its clients."""
import argparse
import base64
from difflib import unified_diff
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
TRANSIT = HERE.parent
BOOT = TRANSIT.parents[1]
TOOLS = BOOT / "tools"
TX = TOOLS / "otransaction/otransaction"
CRUDE = "860a1c642f2572e2612486e943a921f7d059d0f7"
HOST = {("Linux", "x86_64"): "linux-x64", ("Linux", "aarch64"): "linux-arm64"}[
    platform.system(), platform.machine()]
SEED = BOOT / "seeds" / ("oil-" + HOST)
FLAGS = ["--must-use", "--strict-borrows"]
sys.path.insert(0, str(TOOLS / "omigrate"))
from journal import digest, inspect, locked, publish, wire
sys.path.pop(0)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(*args, data=b"", cwd=None, env=None):
    proc = subprocess.run(args, input=data, capture_output=True, cwd=cwd, env=env, timeout=90)
    if proc.returncode:
        raise RuntimeError((args, proc.returncode, proc.stdout[:1200], proc.stderr[:1200]))
    return proc.stdout


def save(path, obj):
    with path.open("xb") as stream:
        stream.write(wire(obj) + b"\n")


def sha(path):
    return digest(path.read_bytes())


def populate(out):
    """The preimage comes from the checkout, never a second implementation."""
    run("sha256sum", "--check", "SHA256SUMS", cwd=BOOT)
    crude = out / "crude"
    crude.mkdir()
    archive = run("git", "-C", os.environ["CRUDE_ROOT"], "archive", CRUDE, "src",
                  "tools/density.sh", "tests/display.oil", "tests/live.oil", "oil.lock",
                  "LICENSE", "docs/hd-LICENSE.txt", env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))
    run("tar", "-x", "-C", crude, data=archive)
    require((crude / "oil.lock").read_text().strip() == "7f8c078f3cdfca4fc3184e1ba5fbecab2998840d",
            "unexpected Crude Oil pin")
    project = out / "project"
    project.mkdir()
    shutil.copyfile(HERE / "Oil.lock", project / "Oil.lock")
    for line in (HERE / "Oil.lock").read_text().splitlines():
        expected, name = line.split()
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name == "crude/grid.oil":
            path.write_bytes(run("bash", crude / "tools/density.sh"))
        else:
            src = TRANSIT / name
            if name in ("Oil.pack", "tests.oil", "core/route.oil"):
                src = HERE / path.name
            if name.startswith("crude/"):
                src = crude / "src" / path.name
            shutil.copyfile(src, path)
        require(sha(path) == expected, "stale v1 input " + name)
    return project


def files(project, state):
    paths = ["Oil.pack", *(f["path"] for f in state["files"]), "Oil.lock"]
    hashes = [state["manifestSha256"], *(f["sha256"] for f in state["files"]), state["lockSha256"]]
    result = {}
    for name, expected in zip(paths, hashes):
        data, _ = inspect(project, name)
        require(digest(data) == expected, "stale input " + name)
        result[name] = data
    return result


def diff(before, after):
    lines = []
    for name, old in before.items():
        if old != after[name]:
            lines.extend(unified_diff(old.decode().splitlines(True), after[name].decode().splitlines(True),
                                      "a/" + name, "b/" + name, n=2))
    return "".join(lines).replace("\n \n", "\n\n").encode()


def describe(project):
    return json.loads(run(TX, "describe", project))["before"]


def plan(out):
    project = out / "project"
    with locked(project, "plan"), tempfile.TemporaryDirectory() as temp:
        before = describe(project)
        original = files(project, before)
        # The diff is only a proposal. Index its declarations on a private tree.
        candidate = shutil.copytree(project, Path(temp) / "proposal")
        patch = (HERE / "speed-limit.diff").read_bytes()
        run("patch", "--batch", "--forward", "--fuzz=0", "-p1", data=patch, cwd=candidate)
        after = describe(candidate)
        proposed = files(candidate, after)
        require(diff(original, proposed) == patch, "diff does not reproduce exactly")
        require(before["tests"] == after["tests"] and original["tests.oil"] == proposed["tests.oil"],
                "test changes are outside this migration")
        edits = []
        require(len(before["declarations"]) == len(after["declarations"]), "declarations changed")
        for old, new in zip(before["declarations"], after["declarations"]):
            require(all(old[k] == new[k] for k in ("id", "file", "name", "kind")), "declaration moved")
            path = before["files"][old["file"]]["path"]
            a = original[path][old["start"]:old["end"]]
            b = proposed[path][new["start"]:new["end"]]
            if a != b:
                edits.append(dict(id=old["id"], file=old["file"], start=old["start"], end=old["end"],
                                  old=a.decode(), new=b.decode()))
        intent = json.loads((HERE / "policy.json").read_bytes())
        request = dict(schema="oil.transaction.request.v1", before=before, edits=edits, intent=intent)
        tx = json.loads(run(TX, "validate", project, data=wire(request)))
        require(tx["after"] == after, "unaccounted source or lock change")
        save(out / "transaction.json", tx)
        save(out / "invalidation.json", json.loads(run(TOOLS / "oinvalidate/oinvalidate",
                                                       "project", project, candidate)))
        return tx


def change(out, reverse=False):
    """Only publish a freshly validated transaction or its checked inverse."""
    project = out / "project"
    with locked(project, "rollback" if reverse else "apply"):
        tx = json.loads((out / "transaction.json").read_bytes())
        request = tx["inverse"] if reverse else dict(schema="oil.transaction.request.v1",
            before=tx["before"], intent=tx["intent"], edits=tx["edits"])
        reply = json.loads(run(TX, "validate", project, data=wire(request)))
        if reverse:
            require(reply["after"] == tx["before"] and reply["images"]["after"] == tx["images"]["before"]
                    and reply["images"]["before"] == tx["images"]["after"], "inverse mismatch")
        else:
            require(reply == tx, "transaction changed")
        original = files(project, reply["before"])
        candidate = original.copy()
        for edit in reversed(reply["edits"]):
            name = reply["before"]["files"][edit["file"]]["path"]
            data = candidate[name]
            require(data[edit["start"]:edit["end"]] == edit["old"].encode(), "stale edit")
            candidate[name] = data[:edit["start"]] + edit["new"].encode() + data[edit["end"]:]
        candidate["Oil.lock"] = reply["lock"]["after"].encode()
        review = diff(candidate, original) if reverse else diff(original, candidate)
        require(review == (HERE / "speed-limit.diff").read_bytes(), "unreviewed changes")
        publish(project, original, candidate)
        return dict(before=reply["before"]["snapshot"], after=reply["after"]["snapshot"],
                    images=reply["images"], transactionSha256=sha(out / "transaction.json"))


def native(path, sources, target=HOST):
    run(SEED, "check", "--json", "--all", *FLAGS, *sources)
    run(SEED, "build", *FLAGS, *sources, "-o", path, "--target", target)


def sources(out):
    project = out / "project"
    editor = TRANSIT / "editor"
    crude = out / "crude"
    model = [project / "events/events.oil", project / "core/sim.oil"]
    logic = [*model, project / "core/replay.oil"]
    common = [*model, project / "core/route.oil",
              *(project / "crude" / (name + ".oil") for name in ("grid", "density", "hd_font", "hd", "semantics")),
              *(project / "editor" / (name + ".oil") for name in ("editor", "view", "snapshot"))]
    window = [*common, crude / "src/x11.oil", editor / "window.oil"]
    return {
        "transit": [model[0], project / "events/fixture.oil", *logic[1:], project / "core/cli.oil"],
        "server": [BOOT / "lib/tasks/tasks.oil",
                   *(BOOT / "lib/reactor" / (name + ".oil") for name in ("timers", "reader", "writer")),
                   *logic, project / "server/storage.oil", TRANSIT / "server/main.oil"],
        "app/crossing": [*window, editor / "desktop.oil"],
        "app/replay": [*window, crude / "tests/display.oil", editor / "replay.oil"],
        "app/crossing.wasm": [*common, editor / "web.oil"],
        "oil-wasm": [BOOT / "targets/wasm" / (name + ".oil") for name in ("source", "binary", "compile")],
    }


def build(out):
    app = out / "app"
    app.mkdir()
    crude = out / "crude"
    inputs = sources(out)
    flags = ["--runtime", "--locations"]
    with locked(out / "project", "validate"):
        tx = json.loads((out / "transaction.json").read_bytes())
        require(describe(out / "project") == tx["after"], "expected the reviewed migrated project")
        for label, paths in inputs.items():
            if not label.endswith(".wasm"):
                native(out / label, paths)
        run(out / "oil-wasm", *flags, *inputs["app/crossing.wasm"], "-o", app / "crossing.wasm")
        template = TRANSIT / "editor/index.html"
        page = template.read_text()
        help_tag = '<div id="help">'
        require(page.count("INLINE_WASM") == page.count(help_tag) == 1, "unexpected HTML template")
        page = page.replace(help_tag, help_tag + """
    <p>Press L or choose Speed. Type 0 to close the route or 1–16 to set a limit.
    Backspace clears the field to Auto (16). Enter or Apply restarts the trip
    and clears dwell. Escape cancels the draft.</p>""")
        wasm = base64.b64encode((app / "crossing.wasm").read_bytes()).decode()
        (app / "index.html").write_text(page.replace("INLINE_WASM", wasm))
        shutil.copyfile(crude / "LICENSE", app / "crude-LICENSE.txt")
        shutil.copyfile(crude / "docs/hd-LICENSE.txt", app / "hd-LICENSE.txt")

    def filename(path):
        return str(path.relative_to(out if out in path.parents else BOOT.parent))

    artifacts = {label: sha(out / label) for label in inputs}
    artifacts.update({"app/" + p.name: sha(p) for p in app.iterdir()})
    report = dict(schema="oil.transit.build.v2", target=HOST, seed=SEED.name, seedSha256=sha(SEED),
                  crude=CRUDE, flags=FLAGS, wasmFlags=flags, artifacts=artifacts,
                  compilerSourceSha256=sha(BOOT / "oil.oil"), writeVersion=2, readVersions=[1, 2],
                  transactionSha256=sha(out / "transaction.json"), policySha256=sha(HERE / "policy.json"),
                  diffSha256=sha(HERE / "speed-limit.diff"), templateSha256=sha(template),
                  inputs={k: [[filename(p), sha(p)] for p in paths] for k, paths in inputs.items()})
    save(app / "build.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rollback", action="store_true", help="restore the original locked project")
    mode.add_argument("--apply", action="store_true", help="reapply after rollback")
    args = parser.parse_args()
    out = args.directory.resolve()
    if args.rollback or args.apply:
        print(json.dumps(change(out, args.rollback)))
    else:
        out.mkdir()
        populate(out)
        plan(out)
        save(out / "apply.json", change(out))
        build(out)
        print(out / "app/index.html")


if __name__ == "__main__":
    main()
