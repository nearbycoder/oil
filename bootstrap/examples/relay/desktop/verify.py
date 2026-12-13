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
    deadline = time.monotonic() + 15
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


def reply(listener, token, request, expected, status, board):
    stream, _ = listener.accept()
    stream.settimeout(5)
    with stream, stream.makefile("rb") as wire:
        require(wire.readline() == request + b" HTTP/1.1\r\n", "Wrong recovery request")
        headers = http.client.parse_headers(wire)
        require(headers["Authorization"] == "Bearer " + token.decode(), "Missing test authorization")
        size = int(headers.get("Content-Length", 0))
        payload = json.loads(wire.read(size)) if size else None
        require(payload == expected, "Draft or revision lost during conflict recovery")
        body = json.dumps(board).encode()
        stream.sendall(b"HTTP/1.1 " + status + b"\r\nConnection: close\r\nContent-Type: application/json\r\n"
                       b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)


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
                # Lose an HTTP race before the push arrives. After refreshing,
                # ignore a late frame and preserve the original draft for a
                # deliberate second Enter, with the new revision.
                current = dict(board, me=1, revision=board["revision"] + 1)
                message = dict(revision=board["revision"], card=3, text="ok")
                peer("submit")
                reply(listener, token, b"POST /api/comments", message, b"409 Conflict", {})
                reply(listener, token, b"GET /api/board", None, b"200 OK", current)
                stream.sendall(frame + b"\x89\x04ping")
                masked(wire, 10, b"ping")
                require(not select.select([listener], [], [], 1.3)[0], "Unexpected background HTTP request")
                peer("submit")
                current["comments"] = [*current["comments"], dict(id=2, card=3, author=1, text="ok")]
                message["revision"] = current["revision"]
                current["revision"] += 1
                reply(listener, token, b"POST /api/comments", message, b"200 OK", current)
                stream.sendall(b"\x88\x02\x03\xf0")
                masked(wire, 8, b"\x03\xf0")
                require(not select.select([listener], [], [], 1.3)[0], "Retried a rejected key")
                peer("quit")
                require(app.wait(timeout=5) == 0, "Window could not exit after reconnect")


def editing_window(args, env, key, peer, state):
    # Primary X keysyms and state masks, sent by the independent Oil peer.
    special = {"backspace": 65288, "tab": 65289, "enter": 65293, "esc": 65307, "home": 65360,
               "left": 65361, "right": 65363, "down": 65364, "end": 65367, "delete": 65535}

    def keys(*names):
        codes = []
        for name in names:
            key = name.split("+")[-1]
            symbol = ord(key) if len(key) == 1 else special[key]
            modifiers = 4 * ("ctrl+" in name) + ("shift+" in name)
            codes.append(modifiers * 65536 + symbol)
        peer("keys", *codes)

    def doc():
        return json.loads(peer("controls"))

    def control(label):
        return next((item for item in doc()["controls"] if item["label"] == label), {})

    def wait_control(label, **data):
        def matches():
            item = control(label)
            return item and all(item.get(k) == v for k, v in data.items())
        until(app, matches, f"Missing control {label!r} with {data!r}")

    def card():
        return next(c for c in state()["cards"] if c["id"] == 3)

    def update(**changes):
        return state(dict(card(), revision=state()["revision"], **changes), "PUT")["revision"]

    def title_pixels():
        data = rgb(command([*args, "--preview"]))
        return b"".join(data[(y * 1200 + 872) * 3:(y * 1200 + 1176) * 3] for y in range(128, 225))

    update(title="Caf? ?? ?")
    fallback = title_pixels()
    initial = "Café ΩЖ 🚲"
    update(title=initial)
    require(fallback != title_pixels(), "Supported non-ASCII glyphs rendered as question marks")
    expected = rgb(command([*args, "--preview"]))
    with running([*args, "--cookie"], env=dict(env, RELAY_ACCESS_TEXT="1"), stdin=subprocess.PIPE) as app:
        app.stdin.write(key)
        app.stdin.close()
        until(app, lambda: peer("pixels") == expected, "Window lost the UTF-8 title")
        wait_control("Edit card", value=initial)
        require(Path(args[-1]).read_text().strip() not in json.dumps(doc()), "Credential in semantics")

        # A 900 x 570 image centered in a 900 x 640 window. Check physical
        # rendering, published bounds and a real click in fitted coordinates.
        peer("resize", 900, 640)
        until(app, lambda: doc()["width"] == 900, "Window did not resize")
        wait_control("Edit card", bounds=[762, 101, 56, 24])
        small = peer("pixels", 900, 640)
        for y in range(0, 570, 13):
            for x in range(0, 900, 17):
                a = ((35 + y) * 900 + x) * 3
                b = ((y * 760 // 570) * 1200 + x * 1200 // 900) * 3
                require(small[a:a+3] == expected[b:b+3], "Resized window has incorrect pixels")
        peer("tap", 790, 112)
        wait_control("Title", value=initial)
        require(control("Title")["id"] == doc()["focus"], "No keyboard focus in title editor")
        wait_control("Save changes", disabled=True)
        peer("resize", 1200, 760)
        until(app, lambda: doc()["width"] == 1200, "Window did not return to original size")

        # Both Enter presses below commit a scalar, without saving a card.
        keys("ctrl+a", "shift+c", "a", "f", "ctrl+shift+u", "e", "9", "enter",
             "ctrl+shift+u", "3", "a", "9", "enter", "shift+left", "ctrl+c")
        wait_control("Copied to clipboard.")
        wait_control("Title", value="CaféΩ")
        require(peer("clipboard") == "Ω".encode(), "Wrong UTF-8 selection copied")
        peer("paste", "Ж🚲")
        wait_control("Title", value="CaféЖ🚲")
        keys("backspace", "ctrl+x")
        wait_control("Title", value="")
        require(peer("clipboard") == "CaféЖ".encode(), "Cut or multibyte backspace damaged text")
        keys("ctrl+v")
        wait_control("Title", value="CaféЖ")
        keys("home", "right", "shift+end", "delete")
        wait_control("Title", value="C")
        peer("early", "ôte")
        wait_control("Title", value="Côte")
        require(card()["title"] == initial, "Enter submitted stale text while paste was pending")
        keys("ctrl+z")
        wait_control("Title", value="C")
        keys("ctrl+shift+z")
        wait_control("Title", value="Côte")

        # Keep the selection on rejection, even when the next paste fills
        # the field to the exact UTF-8 byte limit.
        peer("select")
        peer("paste", "é" * 41)
        wait_control("Text unchanged. Use one line within the byte limit.")
        wait_control("Title", value="Côte")
        title = "é" * 36 + "ΔЖ🚲"
        peer("paste", title)
        wait_control("Title", value=title)
        keys("tab", "down", "enter")
        until(app, lambda: card() == dict(id=3, title=title, lane=2, assignee=2), "Rename and reassign")
        keys("ctrl+c")
        wait_control("Copied to clipboard.")
        require(peer("clipboard") == title.encode(), "Stored title was altered")

        keys("c")
        peer("paste", "Line 1\nLine 2")
        wait_control("Text unchanged. Use one line within the byte limit.")
        wait_control("Comment", value="")
        comment = "éΩ🚲" * 30
        peer("paste", comment)
        wait_control("Comment", value=comment)
        keys("enter")
        until(app, lambda: state()["comments"][-1]["text"] == comment, "240-byte comment lost")

        # An asynchronous conversion belongs only to the editor requesting it.
        keys("e")
        peer("late", "wrong draft")
        wait_control("Comment", value="z")
        keys("ctrl+c")
        wait_control("Copied to clipboard.")
        require(peer("clipboard") == b"z", "Paste followed the user to a different field")

        # Exercise history wrap and dropping the redo branch on another edit.
        keys("esc", "e", "ctrl+a", *"abcdefghijklmn", *(13 * ["ctrl+z"]), "ctrl+y", "x", "ctrl+y")
        wait_control("Title", value="abcx")
        keys("ctrl+a", "a", "b")
        wait_control("Title", value="ab")
        version = update(title="Changed elsewhere", assignee=1)
        wait_control("Keep my edits")
        wait_control("Save changes", disabled=True)
        keys("enter", "ctrl+k")
        wait_control("Save changes", disabled=False)
        require(state()["revision"] == version, "Overwrote another user's edit before resolving")
        peer("tap", 1080, 666)
        until(app, lambda: card()["title"] == "ab" and card()["assignee"] == 2,
              "Explicitly retained edit was lost")
        keys("e", "home", "x")
        wait_control("Title", value="xab")
        update(title="Latest")
        wait_control("Load latest", value="Latest")
        keys("ctrl+l")
        wait_control("Title", value="Latest")
        wait_control("Save changes", disabled=True)
        keys("ctrl+z", "ctrl+c")
        wait_control("Copied to clipboard.")
        require(peer("clipboard") == b"Latest", "Undo restored discarded text after reloading")

        # Losing the target must never change another card. Saving a copy
        # as a new card requires a separate decision and another submit.
        version = state({"revision": state()["revision"], "id": 3}, "DELETE")["revision"]
        wait_control("Copy to new card")
        keys("enter", "ctrl+k")
        wait_control("Create card", disabled=False)
        require(state()["revision"] == version, "A deleted card edit was retargeted")
        keys("enter")
        until(app, lambda: state()["cards"][-1]["title"] == "Latest", "Copy to new card failed")
        new_id = state()["cards"][-1]["id"]
        keys("delete")
        wait_control("Delete card", keys="Enter", disabled=False)
        require(control("Delete card")["id"] == doc()["focus"], "Incorrect confirmation focus")
        version = state({"revision": version + 1, "card": new_id, "text": "New comment"})["revision"]
        wait_control("Delete card", keys="Enter", disabled=True)
        require(control("Cancel")["id"] == doc()["focus"], "Stale confirmation still has focus")
        keys("enter", "esc")
        wait_control("Delete card", keys="Delete")
        require(state()["revision"] == version, "Stale delete confirmation took effect")
        peer("tap", 1130, 103)
        wait_control("Delete card", keys="Enter", disabled=False)
        peer("tap", 1090, 662)
        until(app, lambda: state()["revision"] == version + 1, "Confirmed deletion failed")
        final = state()
        require(all(c["id"] != new_id for c in final["cards"]) and
                all(c["card"] != new_id for c in final["comments"]), "Delete left card data")
        peer("quit")
        require(app.wait(timeout=5) == 0, "Edited window could not exit")


@contextlib.contextmanager
def private_display(xvfb, work, prefix):
    # Never touch the user's existing display. This one has a single window.
    cookie = secrets.token_bytes(16)
    auth = work / "display.auth"
    auth.write_bytes(b"\xff\xff\0\0\0\0\0\x12MIT-MAGIC-COOKIE-1\0\x10" + cookie)
    server = [xvfb, "-displayfd", "1", "-screen", "0", "1280x800x24",
              "-noreset", "-nolisten", "tcp", "-auth", auth]
    with running(server, stdout=subprocess.PIPE) as display:
        ident = number(display)
        env = dict(os.environ, DISPLAY=f":{ident}", RELAY_ACCESS_TEXT="")
        key = cookie.hex().encode()

        def peer(action, *params):
            task = subprocess.run([*prefix, work / "peer", f"/tmp/.X11-unix/X{ident}", action,
                                   *map(str, params)], input=key, capture_output=True, timeout=10)
            if action != "pixels":
                require(task.returncode == 0, f"Peer failed at {action}: {task.stderr!r}")
            return task.stdout

        yield env, key, peer


def revision_area(data):
    return b"".join(data[(y * 1200 + 1000) * 3:(y + 1) * 1200 * 3]
                    for y in range(710, 760))


def interactive(xvfb, work, port, preview, args, prefix):
    with private_display(xvfb, work, prefix) as (env, key, peer):
        def state(payload=None, method="POST"):
            token = (work / "data" / "sam.key").read_text().strip()
            headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
            with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as con:
                if payload is None:
                    con.request("GET", "/api/board", headers=headers)
                else:
                    path = "/api/comments" if method == "POST" else "/api/cards"
                    con.request(method, path, json.dumps(payload), headers)
                reply = con.getresponse()
                require(reply.status == 200, "Second client failed")
                return json.load(reply)

        interrupted_window(work, args, env, key, peer, state(), preview)
        with running([*args, "--cookie"], env=env, stdin=subprocess.PIPE) as app:
            app.stdin.write(key)
            app.stdin.close()
            until(app, lambda: peer("pixels") == preview, "X11 disagrees with PNG preview")
            public = json.loads(peer("controls"))
            require(public["title"] == "Relay" and public["version"] == 1, "Missing semantics")
            require(all("value" not in item for item in public["controls"]), "Published private text")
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
                expected = revision_area(rgb(command([*args, "--preview"])))
                until(app, lambda: revision_area(peer("pixels")) == expected,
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
            state({"revision": rev + 7, "id": 7}, method="DELETE")
            wait_revision()
            peer("submit")
            peer("quit")
            require(app.wait(timeout=5) == 0, "Window could not exit")
            require(state()["revision"] == rev + 8, "Draft retargeted after deletion")
        editing_window(args, env, key, peer, state)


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
        "crudeRevision": (HERE / "crude.rev").read_text().strip(),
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
