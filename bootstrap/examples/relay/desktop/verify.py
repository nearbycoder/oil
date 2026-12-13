"""Run from the Oil root with the path to a built Relay server."""
import argparse
import base64
import contextlib
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import select
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import zlib

HERE = Path(__file__).resolve().parent
PAGE = HERE.parent / "web" / "index.html"


def require(test, message):
    if not test:
        raise RuntimeError(message)


@contextlib.contextmanager
def running(args, **kwargs):
    with subprocess.Popen(args, **kwargs) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)


def number(proc):
    require(select.select([proc.stdout], [], [], 10)[0], "No server reply")
    value = proc.stdout.readline().strip()
    require(value.isdigit(), "Server failed at startup")
    return int(value)


def rgb(png):
    # Crude emits one unfiltered, true-color IDAT chunk.
    require(png[:8] == b"\x89PNG\r\n\x1a\n" and png[12:16] == b"IHDR", "Bad PNG")
    require(struct.unpack(">IIBB", png[16:26]) == (1200, 760, 8, 2), "Wrong preview format")
    require(png[37:41] == b"IDAT", "No image data")
    data = zlib.decompress(png[41:41 + int.from_bytes(png[33:37], "big")])
    require(len(data) == 760 * 3601 and not any(data[::3601]), "Unexpected PNG rows")
    return b"".join(data[i + 1:i + 3601] for i in range(0, len(data), 3601))


def command(args, **kwargs):
    return subprocess.check_output(args, timeout=15, **kwargs)


def until(proc, check, message):
    deadline = time.monotonic() + 7
    while proc.poll() is None:
        if check():
            return
        if time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    raise RuntimeError(message)


def masked(wire, opcode, expected):
    require(wire.read(2) == bytes([128 | opcode, 128 | len(expected)]), "Expected a masked client frame")
    mask = wire.read(4)
    payload = wire.read(len(expected))
    require(len(mask) == 4 and bytes(c ^ mask[i % 4] for i, c in enumerate(payload)) == expected,
            "Wrong client frame")


@contextlib.contextmanager
def opening(listener, token, invalid=False):
    stream, _ = listener.accept()
    stream.settimeout(5)
    with stream, stream.makefile("rb") as wire:
        require(wire.readline() == b"GET /api/live HTTP/1.1\r\n", "Expected a subscription")
        headers = {}
        while True:
            line = wire.readline()
            if line == b"\r\n":
                break
            name, value = line.rstrip(b"\r\n").split(b": ", 1)
            headers[name.lower()] = value
        require(b"authorization" not in headers, "Unexpected key in opening request")
        nonce = headers[b"sec-websocket-key"]
        require(len(base64.b64decode(nonce, validate=True)) == 16, "Bad opening nonce")
        digest = hashlib.sha1(nonce + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()
        accept = base64.b64encode(bytes(20) if invalid else digest)
        stream.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                       b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        if invalid:
            require(wire.read(1) == b"", "Client sent data after a bad handshake")
        else:
            masked(wire, 1, b"Bearer " + token)
        yield stream, wire


def interrupted_window(work, args, env, key, peer, board, preview):
    # A controlled peer can pause in the middle of a snapshot, independently
    # of the real Oil server. Use a disposable test credential throughout.
    token = b"1" * 32
    path = work / "fixture.key"
    path.write_bytes(token + b"\n")
    data = json.dumps(dict(board, me=1)).encode().ljust(65536)
    frame = b"\x81\x7f" + struct.pack(">Q", len(data)) + data
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(2)
        listener.settimeout(5)
        cmd = [*args[:-2], str(listener.getsockname()[1]), path, "--cookie"]
        with running(cmd, env=env, stdin=subprocess.PIPE) as app:
            app.stdin.write(key)
            app.stdin.close()
            with opening(listener, token, invalid=True):
                pass
            with opening(listener, token) as (stream, wire):
                stream.sendall(frame + b"\x89\x04ping")
                masked(wire, 10, b"ping")
                until(app, lambda: peer("pixels") == preview, "Large pushed frame did not render")
                stream.sendall(frame[:5000])
                peer("draft")
                offset = (406 * 1200 + 920) * 3
                until(app, lambda: peer("pixels")[offset:offset + 3] == b"\x58\x3e\xe0",
                      "Partial frame blocked the editor")
                draft = peer("pixels")
            with opening(listener, token) as (stream, wire):
                stream.sendall(frame)
                until(app, lambda: peer("pixels") == draft, "Draft lost on reconnect")
                require(not select.select([listener], [], [], 1.3)[0], "Unexpected background HTTP request")
                stream.sendall(b"\x88\x02\x03\xf0")
                masked(wire, 8, b"\x03\xf0")
                require(not select.select([listener], [], [], 1.3)[0], "Retried a rejected key")
                peer("quit")
                require(app.wait(timeout=5) == 0, "Window could not exit after reconnect")


def interactive(xvfb, work, port, preview, args, prefix):
    # Never touch the user's existing display. This one has a single window.
    cookie = secrets.token_bytes(16)
    auth = work / "display.auth"
    auth.write_bytes(b"\xff\xff\0\0\0\0\0\x12MIT-MAGIC-COOKIE-1\0\x10" + cookie)
    server = [xvfb, "-displayfd", "1", "-screen", "0", "1280x800x24",
              "-noreset", "-nolisten", "tcp", "-auth", auth]
    with running(server, stdout=subprocess.PIPE) as display:
        ident = number(display)
        env = dict(os.environ, DISPLAY=f":{ident}")
        key = cookie.hex().encode()

        def peer(action):
            task = subprocess.run([*prefix, work / "peer", f"/tmp/.X11-unix/X{ident}", action],
                                  input=key, capture_output=True, timeout=5)
            if action != "pixels":
                require(task.returncode == 0, f"Peer failed at {action}")
            return task.stdout

        def state(payload=None, remove=False):
            token = (work / "data" / "sam.key").read_text().strip()
            headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
            with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as con:
                if payload is None:
                    con.request("GET", "/api/board", headers=headers)
                elif remove:
                    con.request("DELETE", "/api/cards", json.dumps(payload), headers)
                else:
                    con.request("POST", "/api/comments", json.dumps(payload), headers)
                reply = con.getresponse()
                require(reply.status == 200, "Second client failed")
                return json.load(reply)

        interrupted_window(work, args, env, key, peer, state(), preview)
        with running([*args, "--cookie"], env=env, stdin=subprocess.PIPE) as app:
            app.stdin.write(key)
            app.stdin.close()
            until(app, lambda: peer("pixels") == preview, "X11 disagrees with PNG preview")
            rev = state()["revision"]
            state({"revision": rev, "card": 3, "text": "New draft from Sam"})
            updated = rgb(command([*args, "--preview"]))
            require(preview != updated, "New comment missing in preview")
            until(app, lambda: peer("pixels") == updated, "Missed the second client's live update")
            peer("drag")
            until(app, lambda: state()["cards"][0]["lane"] == 2, "Drag to Done")
            peer("new")
            until(app, lambda: state()["cards"][-1] == {
                "id": 7, "assignee": 1, "lane": 1, "title": "Hi"}, "New card")
            peer("move")
            until(app, lambda: state()["cards"][-1]["lane"] == 2, "Move by keyboard")
            peer("comment")
            until(app, lambda: state()["comments"][-1] == {
                "id": 3, "card": 7, "author": 1, "text": "q a!"}, "Post comment")
            require(state()["revision"] == rev + 5, "Unexpected extra write")

            # Match only the revision footer while the inspector contains a draft.
            def wait_revision():
                def footer(data):
                    return b"".join(data[(y * 1200 + 1000) * 3:(y + 1) * 1200 * 3]
                                    for y in range(710, 760))
                expected = footer(rgb(command([*args, "--preview"])))
                until(app, lambda: footer(peer("pixels")) == expected,
                      "Missed revision while composing")

            def draft():
                peer("draft")
                offset = (406 * 1200 + 920) * 3
                until(app, lambda: peer("pixels")[offset:offset + 3] == b"\x58\x3e\xe0",
                      "Comment editor did not open")

            draft()
            state({"revision": rev + 5, "card": 3, "text": "Another update"})
            wait_revision()
            peer("submit")
            until(app, lambda: state()["comments"][-1] == {
                "id": 5, "card": 7, "author": 1, "text": "ok"}, "Draft lost during refresh")
            draft()
            state({"revision": rev + 7, "id": 7}, remove=True)
            wait_revision()
            peer("submit")
            peer("quit")
            require(app.wait(timeout=5) == 0, "Window could not exit")
            require(state()["revision"] == rev + 8, "Draft retargeted after deletion")


def verify(work, server, require_x11):
    xvfb = os.environ.get("XVFB") or shutil.which("Xvfb")
    require(xvfb or not require_x11, "Set XVFB to a local Xvfb executable")
    desktop = work / "desktop"
    env = dict(os.environ, RELAY_TEST_PEER=str(work / "peer"))
    subprocess.run([HERE / "build.sh", desktop], env=env, check=True)
    host = "linux-arm64" if os.uname().machine == "aarch64" else "linux-x64"
    target = os.environ.get("OIL_TARGET", host)
    prefix = []
    if target != host:
        name = "QEMU_AARCH64" if target == "linux-arm64" else "QEMU_X86_64"
        require(os.environ.get(name), f"Set {name} to run {target} desktop tests")
        prefix = [os.environ[name]]
    compiler = os.environ.get("OIL_COMPILER", f"bootstrap/seeds/oil-{host}")
    report = {
        "x11": bool(xvfb),
        "compilerSha256": hashlib.sha256(Path(shutil.which(compiler) or compiler).read_bytes()).hexdigest(),
        "target": target,
        "emulated": bool(prefix),
        "flags": ["--checked"],
        "desktopSha256": hashlib.sha256(desktop.read_bytes()).hexdigest(),
    }
    demo = rgb(command([*prefix, desktop, "--preview"]))
    report["demoRgbSha256"] = hashlib.sha256(demo).hexdigest()
    data = work / "data"
    subprocess.run([HERE.parent / "init.sh", data], check=True)
    with running([server, PAGE], cwd=data, stdout=subprocess.PIPE) as proc:
        port = number(proc)
        args = [*prefix, desktop, str(port), data / "avery.key"]
        preview = rgb(command([*args, "--preview"]))
        empty = rgb(command([*prefix, desktop, str(port), data / "ellis.key", "--preview"]))
        require(preview != empty, "Expected distinct workspace previews")
        bad = work / "bad.key"
        for value in (b"x", b"0" * 32 + b"\nextra", b"A" * 32 + b"\n", b"0" * 32 + b"\n"):
            bad.write_bytes(value)
            result = subprocess.run([*prefix, desktop, str(port), bad, "--preview"], capture_output=True, timeout=5)
            require(result.returncode != 0 and not result.stdout, "Unexpected credential accepted")
        if xvfb:
            interactive(xvfb, work, port, preview, args, prefix)
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", type=Path)
    parser.add_argument("--require-x11", action="store_true")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory), options.server.resolve(), options.require_x11)
