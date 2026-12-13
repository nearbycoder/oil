#!/usr/bin/env python3
"""Check actual Chromium and X11 clients against independent OTRP bytes and CLI traces."""
import argparse
import base64
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build import TRANSIT, build, native, replace, require, run, save, sha
from clients import load
from traces import INVALID, LEGACY, SESSION, SETUP, recording, trace

REPLAY = recording(SESSION)
MAP = recording(SETUP[:7] + [(0, 2, 0, 0, 1, 1)] + SETUP[8:13])
FINAL = trace(SESSION).splitlines()[-1].decode()


def browser(out):
    chrome = os.getenv("CHROME") or next((shutil.which(name) for name in (
        "chromium", "chromium-browser", "google-chrome-stable", "google-chrome", "chrome-headless-shell")
        if shutil.which(name)), None)
    require(chrome, "set CHROME to a local Chromium browser")
    files = dict(map=MAP, replay=REPLAY, invalid=recording(INVALID), legacy=LEGACY, empty=recording([]))
    test = {k: base64.b64encode(v).decode() for k, v in files.items()}
    script = "const testFiles = " + json.dumps(dict(test, hash=FINAL)) + "\n" + (HERE / "browser-test.js").read_text()
    page = (out / "app/index.html").read_text()
    path = out / "check.html"
    path.write_text(replace(page, "</script>", script + "\n</script>"))
    proof = {}
    for name in ("exercise", "restore"):
        command = [chrome, "--headless", "--disable-gpu", "--disable-background-networking",
                   "--no-first-run", "--disable-sync", "--host-resolver-rules=MAP * ~NOTFOUND",
                   "--window-size=1200,960", "--virtual-time-budget=20000", "--dump-dom",
                   f"--user-data-dir={out / 'profile'}", path.as_uri() + "?scale=1&" + name]
        proc = subprocess.run(command, capture_output=True, text=True, timeout=90)
        found = re.search(r'<pre id="proof">(.+?)</pre>', proc.stdout)
        require(proc.returncode == 0 and found, ("Chromium", name, proc.stderr[-1500:]))
        proof[name] = json.loads(html.unescape(found[1]))
        require("error" not in proof[name], proof[name])
    return dict(version=run(chrome, "--version").decode().strip(), **proof)


def desktop(out, base):
    # Extend Crude's private-display peer with printable keys, Enter and Backspace.
    ui = load("crossing_editor", TRANSIT / "editor/verify.py")
    ui.WORK = out
    crude = base / "crude"
    test = (crude / "tests/live.oil").read_text()
    peer = out / "peer.oil"
    peer.write_text(replace(test, "        x_keyboard();", """        x_keyboard();
        if equal(mode, "type") {
            let keys = arg(2);
            for i in range(len(keys)) {
                let c = byte_or(keys, i, 0);
                test_key(if c == 33 { 65293 } else { if c == 126 { 65288 } else { c } })
            }
        };"""))
    native(out / "peer", [crude / "src" / (name + ".oil") for name in ("surface", "png", "x11")] +
           [crude / "tests/display.oil", peer])
    data = out / "data"
    data.mkdir()
    with ui.display() as display:
        require(display, "install Xvfb or set XSERVER=Xwayland")
        socket, cookie = display

        def launch(keys):
            with subprocess.Popen([out / "app/crossing", "1", socket, "--cookie"], cwd=data,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE) as app:
                try:
                    app.stdin.write(cookie)
                    app.stdin.close()
                    deadline = time.monotonic() + 10
                    while subprocess.run([out / "peer", socket, "type", keys + "q"],
                                         input=cookie, timeout=5, capture_output=True).returncode:
                        require(time.monotonic() < deadline and app.poll() is None, "X11 window unavailable")
                        time.sleep(.025)
                    require(app.wait(timeout=10) == 0, "X11 application failed")
                    state, tree = map(json.loads, app.stdout.readlines())
                    return state
                finally:
                    if app.poll() is None:
                        app.kill()

        state = launch("l0!m.l17!5!.l16!.l~!.ez")
        require(state["applied"] == 17 and state["routes"][0][6] == 16, "desktop undo")
        replay = data / "crossing-replay.otrp"
        network = data / "crossing-map.otrp"
        require(replay.read_bytes() == REPLAY and network.read_bytes() == MAP, "desktop OTRP bytes")
        state = launch("izy.e")
        require(state["lastStepHash"] == FINAL and state["applied"] == 18, "desktop import, redo")
        require(run(base / "transit", "replay", replay) == trace(SESSION), "CLI replay")
        state = launch("o")
        require(state["routes"][0][6] == 0 and state["tick"] == 0, "desktop compact map")
        network.write_bytes(recording(INVALID))
        state = launch("io")
        require(state["applied"] == 18 and "unchanged" in state["hint"], "desktop invalid file")
    return dict(xserver=os.getenv("XSERVER", "Xvfb"), launches=4, replaySha256=sha(replay), hash=FINAL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--sync", type=Path)
    args = parser.parse_args()
    out = args.directory.resolve()
    base = build(out, args.base.resolve() if args.base else None, args.sync)
    report = dict(schema="oil.transit.persistence.verify.v1", build=json.loads((out / "app/build.json").read_bytes()),
                  desktop=desktop(out, base), browser=browser(out), ok=True)
    save(out / "report.json", report)
    print(out / "report.json")


if __name__ == "__main__":
    main()
