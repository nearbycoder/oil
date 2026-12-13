"""Compare the Oil software surface, browser canvas and X11 window after each action."""
import contextlib
import hashlib
import html
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
WORK = Path(sys.argv[1]).resolve()
BUILD = WORK / "build"
SESSION = json.loads((HERE / "session.json").read_text())
KEYS = {"Tab": 65289, "Shift+Tab": 65289, "Enter": 65293, "Escape": 65307, "Backspace": 65288,
        "ArrowLeft": 65361, "ArrowUp": 65362, "ArrowRight": 65363, "ArrowDown": 65364}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def action(event):
    key = event[0]
    if key == "tap":
        return [3, *event[1:]]
    if key in KEYS:
        return [1, KEYS[key], int(key == "Shift+Tab")]
    return [2, ord(event[1] if key == "text" else key), 0]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def native(scale, socket="rgb", cookie=b""):
    args = [str(n) for event in SESSION for n in action(event)]
    frames = WORK / "frames"
    with frames.open("w+b") as stream:
        subprocess.run([BUILD / "replay", str(scale), socket, *args],
                       input=cookie, stdout=stream, check=True, timeout=90)
        stream.seek(0)
        result = []
        size = 784 * 552 * 3 * scale**2
        for i in range(len(SESSION) + 1):
            state = json.loads(stream.readline())
            tree = json.loads(stream.readline())
            pixels = stream.read(size)
            require(len(pixels) == size, f"Truncated native frame {i}")
            result.append(dict(state=state, tree=tree, frame=digest(pixels)))
        require(not stream.read(1), "Unexpected native output")
    frames.unlink()
    return result


def browser(scale, chrome):
    page = (BUILD / "index.html").read_text()
    test = "const recording = " + json.dumps(SESSION) + "\n" + (HERE / "browser-test.js").read_text()
    path = WORK / f"browser{scale}.html"
    path.write_text(page.replace("</script>", test + "\n</script>"))
    args = [chrome, "--headless", "--disable-gpu", "--disable-background-networking",
            "--no-first-run", "--disable-sync", "--host-resolver-rules=MAP * ~NOTFOUND",
            "--window-size=1200,960", "--virtual-time-budget=20000",
            f"--user-data-dir={WORK / ('profile' + str(scale))}", "--dump-dom",
            path.as_uri() + f"?scale={scale}"]
    process = subprocess.run(args, capture_output=True, text=True, timeout=90)
    match = re.search(r'<pre id="proof">(.+?)</pre>', process.stdout)
    require(process.returncode == 0 and match, "Browser replay failed. " + process.stderr[-2000:])
    evidence = json.loads(html.unescape(match.group(1)))
    require(isinstance(evidence, list), f"Browser failed at {scale}x. {evidence}")
    return evidence


@contextlib.contextmanager
def display():
    # Never send replay input to a user's display. Create a private server,
    # with an ephemeral MIT-MAGIC-COOKIE-1, and let it select a free number.
    server = os.environ.get("XSERVER") or shutil.which("Xvfb")
    if not server:
        yield None
        return
    cookie = secrets.token_bytes(16)
    auth = WORK / "auth"
    auth.write_bytes(b"\xff\xff\0\0\0\0\0\x12MIT-MAGIC-COOKIE-1\0\x10" + cookie)
    size = ["-geometry", "1600x1200"] if Path(server).name == "Xwayland" else ["-screen", "0", "1600x1200x24"]
    args = [server, "-displayfd", "1", *size, "-noreset", "-nolisten", "tcp", "-auth", auth]
    with subprocess.Popen(args, stdout=subprocess.PIPE) as proc:
        try:
            require(select.select([proc.stdout], [], [], 10)[0], "X server timeout")
            number = proc.stdout.readline().strip().decode()
            require(number.isdecimal(), "X server failed to start")
            yield (f"/tmp/.X11-unix/X{number}", cookie.hex().encode())
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def desktop(scale, socket, cookie):
    # Exercise the actual interactive binary separately from the replay driver.
    # Crude's peer only accepts a private server with exactly one window.
    def peer(command):
        return subprocess.run([WORK / "peer", socket, command], input=cookie, timeout=5,
                              capture_output=True).returncode == 0

    with subprocess.Popen([BUILD / "crossing", str(scale), socket, "--cookie"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as app:
        try:
            app.stdin.write(cookie)
            app.stdin.close()
            deadline = time.monotonic() + 5
            while not peer("tab"):
                require(time.monotonic() < deadline and app.poll() is None, "Desktop window did not open")
                time.sleep(0.025)
            require(peer("grab") and peer("quit"), "Desktop window lost")
            require(app.wait(timeout=10) == 0, "Desktop failed")
            state, tree = map(json.loads, app.stdout.readlines())
            expected = [(123 // scale - 24) // 16, (218 // scale - 88) // 16]
            require(state["stops"][7] == expected and state["applied"] == 15, "Desktop tap")
            require("focused" in tree["children"][0]["states"], "Desktop focus")
        finally:
            if app.poll() is None:
                app.kill()


def compare(expected, actual, name, compare_frame=True):
    require(len(expected) == len(actual), f"{name} missing checkpoints")
    for i, (a, b) in enumerate(zip(expected, actual)):
        for field in ("state", "tree", "frame") if compare_frame else ("state", "tree"):
            if a[field] != b[field]:
                event = SESSION[i-1] if i else "setup"
                raise ValueError(f"{name} diverged at {i} {event} in {field}\n{a[field]}\n{b[field]}")


def transitions(rows):
    s = [r["state"] for r in rows]
    require(s[0]["tick"] == 7 and s[0]["applied"] == 14, "Initial service")
    require(s[4]["stops"][7:9] == [[5, 10], [6, 11]], "Keyboard stop placement")
    require(s[7]["origin"] == 8 and s[7]["notice"] == 5 and s[7]["routes"] == s[6]["routes"],
            "Identical endpoints must leave the network unchanged")
    require(s[10]["routes"][6][:2] == [8, 7], "Keyboard route")
    require(s[14]["notice"] == 6 and s[14]["draft"] == 25 and s[14]["applied"] == 17,
            "Out-of-range dwell must preserve the previous draft")
    require(s[17]["routes"][6][5] == 20, "Keyboard dwell")
    require("focused" in rows[18]["tree"]["children"][1]["states"] and
            "focused" in rows[19]["tree"]["children"][0]["states"], "Focus traversal")
    require(s[22]["routes"][0][:2] == [0, 6] and s[26]["routes"][0][5] == 42, "Pointer reroute and dwell")
    require(s[27]["routes"][0][3] == 16 and s[30]["stops"][6] == [13, 14], "Advance and move stop")
    require(s[31]["playing"] and not s[32]["playing"], "Play and pause")
    require(s[-1]["applied"] == 21 and s[-1]["tick"] == 9 and s[-1]["routes"][0][3] == 32,
            "Final simulation")
    require(rows[27]["frame"] != rows[26]["frame"], "Simulation must repaint")


def main():
    chrome = os.environ.get("CHROME") or next((path for name in
        ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome", "chrome-headless-shell")
        if (path := shutil.which(name))), None)
    require(chrome, "Set CHROME to a local Chromium executable")
    report = dict(build=json.loads((BUILD / "build.json").read_text()),
                  browser=subprocess.check_output([chrome, "--version"], text=True).strip(),
                  session=SESSION, scales={}, tests={f: digest((HERE / f).read_bytes())
                      for f in ("verify.py", "verify.sh", "browser-test.js", "session.json")})
    baselines = {}
    for scale in (1, 2):
        rows = native(scale)
        transitions(rows)
        if scale == 2:
            compare(baselines[1], rows, "1x vs 2x", compare_frame=False)
        compare(rows, browser(scale, chrome), f"{scale}x Chromium")
        baselines[scale] = rows
        report["scales"][scale] = [
            {"sha256": row["frame"], "state": row["state"], "tree": row["tree"]} for row in rows]
        print(f"{scale}x Chromium canvas matched {len(rows)} native frames, states and Crude trees", file=sys.stderr)
    with display() as peer:
        report["x11"] = bool(peer)
        report["xserver"] = os.environ.get("XSERVER", "Xvfb") if peer else None
        if peer:
            for scale, rows in baselines.items():
                desktop(scale, *peer)
                compare(rows, native(scale, *peer), f"{scale}x X11")
                print(f"{scale}x X11 window matched {len(rows)} frames, states and Crude trees", file=sys.stderr)
        else:
            print("X11 skipped. Install Xvfb or set XSERVER=Xwayland on a Wayland desktop.", file=sys.stderr)
    print(json.dumps(report, separators=(",", ":")))


if __name__ == "__main__":
    main()
