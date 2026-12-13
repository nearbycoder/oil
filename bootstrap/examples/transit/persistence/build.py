#!/usr/bin/env python3
"""Build the persistent editors with an unmodified, migrated Crossing project."""
import argparse
import base64
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "migration"))
from migrate import (BOOT, CRUDE, FLAGS, HOST, SEED, TRANSIT, describe, native, require,
                     run, save, sha, sources)


def replace(text, old, new, count=1):
    require(text.count(old) == count, "unexpected migrated source at " + repr(old))
    return text.replace(old, new)


def clients(out, base):
    """Route live submissions to history. Replay continues to call transit_apply directly."""
    src = out / "src"
    src.mkdir()
    items = sources(base)
    common = items["app/crossing.wasm"][:-1]
    common.insert(2, base / "project/core/replay.oil")
    common.append(HERE / "history.oil")

    def adapt(path, *edits):
        text = path.read_text()
        for edit in edits:
            text = replace(text, *edit)
        result = src / path.name
        result.write_text(text)
        return result

    for i, path in enumerate(common):
        if path.name in ("editor.oil", "route.oil"):
            changes = [("match transit_apply(event)", "match history_submit(event)")]
            if path.name == "editor.oil":
                changes.append(('"label", edit_hint()', '"label", history_hint()'))
            common[i] = adapt(path, *changes)
        if path.name == "view.oil":
            common[i] = adapt(path, ("edit_hint()", "history_hint()"),
                              ('"Arrows move    Enter selects    S stops    C connect    D dwell    L speed"',
                               'history_shortcuts()'))
        if path.name == "snapshot.oil":
            common[i] = adapt(path, ("edit_hint()", "history_hint()"))
    x11, window, desktop = items["app/crossing"][-3:]
    window = adapt(window, ("edit_input(2, if shifted && upper != 0 { upper } else { key }, 0)",
                            "crossing_text(if shifted && upper != 0 { upper } else { key })"),
                   ("edit_input(", "history_input(", 3), ("native, local }", "native, local, fs }"),
                   ("native, local, clock }", "native, local, clock, fs }"))
    desktop = adapt(desktop, ("edit_setup(", "history_setup("), ("stdout, clock", "stdout, clock, fs"))
    return {"crossing": [*common, HERE / "files.oil", x11, window, desktop],
            "crossing.wasm": [*common, HERE / "web.oil"]}


def browser(base, app, sync):
    page = (base / "app/index.html").read_text()
    old = base64.b64encode((base / "app/crossing.wasm").read_bytes()).decode()
    wasm = base64.b64encode((app / "crossing.wasm").read_bytes()).decode()
    page = replace(page, old, wasm)
    page = replace(page, "</style>", (HERE / "bar.css").read_text() + "</style>")
    page = replace(page, "<footer>", (HERE / "bar.html").read_text() + "<footer>")
    page = replace(page, "Reload to start over.", """Use Reset to start over.</p>
    <p>Z undoes one edit and Y redoes it. Save map keeps the stops, routes,
    limits and dwell times with fresh vehicles. Save replay keeps the history
    through the last edit. Open file accepts either kind.</p>
    <p>Press R to watch the history. Space pauses and the period key steps.
    Escape returns to the point where you started watching.""")
    page = replace(page, "  call(op, value, extra)\n  refresh(op !== 4)",
                   "  const head = cells[214]\n  call(op, value, extra)\n  refresh(op !== 4)\n"
                   "  updateFiles()\n  if (head !== cells[214]) changed()")
    script = (HERE / "browser.js").read_text()
    if sync:
        script += "\n{\n" + sync.read_text() + "\n}\n"
    page = replace(page, "</script>", script + "</script>")
    (app / "index.html").write_text(page)
    for name in ("crude-LICENSE.txt", "hd-LICENSE.txt"):
        shutil.copyfile(base / "app" / name, app / name)


def build(out, base=None, sync=None):
    out.mkdir()
    run("sha256sum", "--check", "SHA256SUMS", cwd=BOOT)
    if base is None:
        base = out / "upgraded"
        run(sys.executable, "-IB", TRANSIT / "migration/migrate.py", base)
    tx = json.loads((base / "transaction.json").read_bytes())
    require(describe(base / "project") == tx["after"], "expected the reviewed v2 project")
    prior = json.loads((base / "app/build.json").read_bytes())
    require(prior["target"] == HOST and prior["seedSha256"] == sha(SEED) and prior["crude"] == CRUDE
            and prior["diffSha256"] == sha(TRANSIT / "migration/speed-limit.diff")
            and prior["transactionSha256"] == sha(base / "transaction.json"), "wrong migration")
    for name, digest in prior["artifacts"].items():
        require(sha(base / name) == digest, "changed artifact " + name)
    app = out / "app"
    app.mkdir()
    inputs = clients(out, base)
    native(app / "crossing", inputs["crossing"])
    flags = ["--runtime", "--locations"]
    run(base / "oil-wasm", *flags, *inputs["crossing.wasm"], "-o", app / "crossing.wasm")
    browser(base, app, sync)
    inputs["index.html"] = [base / "app/index.html", HERE / "bar.css", HERE / "bar.html", HERE / "browser.js"]
    if sync:
        inputs["index.html"].append(sync)
    report = dict(schema="oil.transit.persistence.v1", target=HOST, seed=SEED.name,
                  seedSha256=sha(SEED), flags=FLAGS, wasmFlags=flags, crude=CRUDE,
                  compilerSourceSha256=sha(BOOT / "oil.oil"), generatorSha256=sha(base / "oil-wasm"),
                  readVersions=[1, 2], writeVersion=2,
                  migrationSha256=sha(base / "app/build.json"), buildSha256=sha(HERE / "build.py"),
                  inputs={k: [[p.name, sha(p)] for p in paths] for k, paths in inputs.items()},
                  artifacts={p.name: sha(p) for p in sorted(app.iterdir())})
    save(app / "build.json", report)
    return base


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--base", type=Path, help="reuse a trusted local migration output directory")
    parser.add_argument("--sync", type=Path, help="inline the optional browser sync script")
    args = parser.parse_args()
    build(args.directory.resolve(), args.base.resolve() if args.base else None, args.sync)
    print(args.directory / "app/index.html")
