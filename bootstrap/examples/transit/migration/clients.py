"""Run the real CLI, service, Wasm core and Crude clients on the migrated project."""
import importlib.util
import json
import os
from pathlib import Path
import resource
import shutil
import socket
import struct
import subprocess
import sys
import tempfile

from migrate import BOOT, FLAGS, HERE, HOST, SEED, TRANSIT, digest, native, require, run, save, sha, sources
from traces import INVALID, LEGACY, SESSION, SETUP, hashes, recording


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def replay(out, cases, label, cli, test, execute):
    def invoke(image, *args, code=0):
        result = execute(image, *args)
        require(result.returncode == code, (label, args, result.returncode, result.stderr[:500]))
        return result

    require(invoke(test).stdout == b"end of transit tests\n", label + " failed Oil observer")
    saved = label + ".bin"
    invoke(cli, "record", saved)
    require((out / "cases" / saved).read_bytes() == (out / "cases/record.bin").read_bytes(),
            label + " wrong version or record bytes")
    for name, info in cases.items():
        path = name + ".bin"
        if "error" in info:
            proc = invoke(cli, "replay", path, code=2)
            # Wine 11 may print this startup line before the program's first write.
            noise = b"ntsync: up and running.\n"
            error = proc.stderr
            if label == "windows-x64" and error.startswith(noise):
                error = error[len(noise):]
            require(not proc.stdout and error == b"invalid transit file %d\n" % info["error"],
                    (label, path, proc.stdout[:120], proc.stderr[:120]))
        else:
            for attempt in range(2):
                trace = invoke(cli, "replay", path).stdout
                expected = (out / "cases" / (name + ".txt")).read_bytes()
                if trace != expected:
                    a, b = trace.splitlines(True), expected.splitlines(True)
                    tick = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
                    raise ValueError((label, name, attempt, tick, a[tick:tick+1], b[tick:tick+1]))


def service(out, target, command):
    api = load("transit_server", TRANSIT / "server/test.py")
    folder = out / target / "data"
    folder.mkdir()
    path = folder / "transit.bin"

    def check(peer, name):
        data = (out / "cases" / (name + ".bin")).read_bytes()
        trace = list(map(int, (out / "cases" / (name + ".txt")).read_bytes().splitlines()))
        require(api.call(peer, b"G") == path.read_bytes() == data, "server file " + name)
        expected = b"H" + struct.pack("<I", len(trace)) + b"".join(struct.pack("<Q", n) for n in trace)
        require(api.call(peer, b"H") == expected, "server hashes " + name)

    path.write_bytes(LEGACY)
    with api.running(command, folder) as (port, _), api.connect(port) as client:
        check(client, "legacy")
    # The editor starts with the same 14 edits. Only a successful append can
    # promote the file. Reject an entire batch even if the first edit is valid.
    base = recording(SETUP, 1)
    path.write_bytes(base)
    close = recording(SESSION[:15])[-16:]
    invalid = recording(INVALID)[-16:]
    suffix = recording(SESSION)[16 * 16:]
    # A kill during the first v2 save must not promote a partial file.
    tmp = folder / ".oil.tmp"
    with api.running(command, folder, crash=True) as (port, proc), api.connect(port) as client:
        cap = len(base) + 15
        resource.prlimit(proc.pid, resource.RLIMIT_CORE, (0, 0))
        resource.prlimit(proc.pid, resource.RLIMIT_FSIZE, (cap, cap))
        client.sendall(api.frame(b"E" + close))
        require(client.recv(1) == b"", "interrupted save acknowledged")
    require(path.read_bytes() == base and tmp.read_bytes() == recording(SESSION[:15])[:-1],
            "interrupted promotion damaged the acknowledged file")
    with api.running(command, folder) as (port, _), api.connect(port) as client, api.connect(port) as feed:
        require(not tmp.exists(), "abandoned candidate survived restart")
        api.subscribe(feed)
        require(api.receive(feed) == base, "v1 feed")
        require(api.call(client, b"E" + close + invalid) == api.error(11), "invalid batch accepted")
        require(api.call(client, b"G") == path.read_bytes() == base, "failed upgrade changed v1")
        api.quiet(feed)
        # Cancel a partial save by closing its incomplete request.
        with api.connect(port) as writer:
            writer.sendall(api.frame(b"E" + close)[:-1])
            writer.shutdown(socket.SHUT_WR)
            require(writer.recv(1) == b"", "incomplete save acknowledged")
        require(api.call(client, b"G") == base, "cancelled save changed v1")
        require(api.call(client, b"E" + close) == api.ack(15), "closure acknowledgement")
        require(api.receive(feed) == recording(SESSION[:15]), "wrong closure push")
        require(api.call(client, b"E" + invalid) == api.error(11), "speed 17 accepted")
        check(client, "closed")
        api.quiet(feed)
        require(api.call(client, b"E" + suffix) == api.ack(18), "limit acknowledgement")
        require(api.receive(feed) == recording(SESSION), "wrong speed push")
        check(client, "session")
    with path.open("ab") as stream:
        stream.write(invalid[:13])
    with api.running(command, folder) as (port, _), api.connect(port) as client:
        check(client, "session")
        require(api.call(client, b"E" + suffix) == api.ack(18), "retry after restart")
        require(api.call(client, b"E" + invalid) == api.error(19), "conflicting retry")
        check(client, "session")
    # Exercise the original slow-subscriber test with v2 expected headers.
    api.recording = lambda body: b"OTRP" + struct.pack("<HHII", 2, 16, 42, len(body) // 16) + body
    api.pressure(command, folder)
    return dict(legacyTicks=9977, cancelledPartialSave=True, interruptedUpgradeBytes=cap,
                invalidReason=11, conflictReason=19,
                repairedTailBytes=13, acknowledged=[15, 18, 18], slowSubscriberReconnected=True,
                restartedSha256=digest(recording(SESSION)))


def platforms(out, cases):
    inputs = sources(out)
    logic = [inputs["transit"][i] for i in (0, 2, 3)]
    observer = [*logic, out / "project/core/route.oil", HERE / "observe.oil"]
    cwd = out / "cases"
    result = {}
    arm = os.environ.get("QEMU_AARCH64") or shutil.which("qemu-aarch64")
    x64 = os.environ.get("QEMU_X86_64") or shutil.which("qemu-x86_64")
    wine = os.environ.get("WINE") or shutil.which("wine")

    def runner(prefix, env=None):
        def execute(image, *args):
            return subprocess.run([*prefix, image, *args], cwd=cwd, env=env, timeout=60, capture_output=True)
        return execute

    for target, emu in (("linux-x64", x64), ("linux-arm64", arm)):
        folder = out / target
        folder.mkdir()
        cli, server = out / "transit", out / "server"
        if target != HOST:
            cli, server = folder / "transit", folder / "server"
            native(cli, inputs["transit"], target)
            native(server, inputs["server"], target)
        test = folder / "observe"
        native(test, observer, target)
        row = dict(compiler=sha(SEED), flags=FLAGS, cli=sha(cli), server=sha(server), observer=sha(test),
                   execution="built only")
        if target == HOST or emu:
            prefix = [] if target == HOST else [emu]
            replay(out, cases, target, cli, test, runner(prefix))
            row.update(execution="native" if not prefix else "QEMU", service=service(out, target, [*prefix, server]))
        result[target] = row
        print(target, row["execution"], file=sys.stderr, flush=True)

    for mode, flags in (("standalone", ["--locations"]), ("runtime", ["--runtime", "--locations"])):
        core, test = out / (mode + ".wasm"), out / (mode + "-observe.wasm")
        run(out / "oil-wasm", *flags, *logic, TRANSIT / "core/wasm.oil", "-o", core)
        run(out / "oil-wasm", *flags, *observer, "-o", test)
        for attempt in range(2):
            run("node", TRANSIT / "core/check-wasm.mjs", core, test, *(cwd / name for name in cases))
        result["wasm-" + mode] = dict(compiler=sha(out / "oil-wasm"), flags=flags, core=sha(core),
                                      observer=sha(test), execution=run("node", "--version").decode().strip())

    mac = BOOT / "targets/macos"
    run(mac / "rebuild.sh", out / "darwin")
    require(sha(out / "darwin/oil-macos") == sha(BOOT / "seeds/oil-macos-arm64"), "Darwin seed mismatch")
    pe = out / "oil-windows"
    run(SEED, "build", *(BOOT / "targets/windows" / (name + ".oil") for name in
                         ("source", "expressions", "statements", "pe", "x64", "main")), "-o", pe)
    for target, compiler, flags in (("macos-arm64", out / "darwin/oil-cross", FLAGS), ("windows-x64", pe, [])):
        cli, test = out / (target + ".exe"), out / (target + "-observe.exe")
        for path, ordered in ((cli, inputs["transit"]), (test, observer)):
            run(compiler, "check", "--json", *(["--all"] if flags else []), *flags, *ordered)
            run(compiler, "build", *flags, *ordered, "-o", path)
        row = dict(compiler=sha(compiler), flags=flags, cli=sha(cli), observer=sha(test), execution="built only")
        if compiler == pe and wine:
            with tempfile.TemporaryDirectory() as temp:
                env = dict(os.environ, WINEPREFIX=str(Path(temp) / "wine"), WINEDEBUG="-all",
                           WINEDLLOVERRIDES="winemenubuilder.exe,mscoree,mshtml=")
                env.pop("DISPLAY", None)
                env.pop("WAYLAND_DISPLAY", None)
                server = Path(shutil.which(wine)).with_name("wineserver")
                try:
                    replay(out, cases, target, cli, test, runner([wine], env))
                finally:
                    if server.is_file():
                        run(server, "-w", env=env)
            row["execution"] = run(wine, "--version").decode().strip()
        if compiler != pe and (HOST == "linux-arm64" or arm):
            sys.path.insert(0, str(mac))
            from verify_shared import execute
            sys.path.pop(0)

            def adapter(path, *args):
                return execute(out / "darwin", [] if HOST == "linux-arm64" else [arm], path.read_bytes(),
                               args=[args[0], str(cwd / args[1])] if args else ())

            replay(out, cases, target, cli, test, adapter)
            row["execution"] = "Linux ARM64 syscall adapter" + ("" if HOST == "linux-arm64" else " under QEMU")
        result[target] = row
        print(target, row["execution"], file=sys.stderr, flush=True)
    return result


def editor(out):
    ui = load("crossing_editor", TRANSIT / "editor/verify.py")
    ui.BUILD = out / "app"
    chrome = os.environ.get("CHROME") or next((path for name in (
        "chromium", "chromium-browser", "google-chrome-stable", "google-chrome", "chrome-headless-shell")
        if (path := shutil.which(name))), None)
    require(chrome, "set CHROME to a Chromium-family browser")
    crude = out / "crude"
    session = json.loads((HERE / "session.json").read_bytes())
    trace = list(hashes(SESSION))
    scales = {}
    with tempfile.TemporaryDirectory() as temp:
        ui.WORK = Path(temp)
        native(ui.WORK / "peer", [crude / "src" / (name + ".oil") for name in ("surface", "png", "x11")] +
               [crude / "tests/display.oil", crude / "tests/live.oil"])
        # Reuse the v1 route, stop and timetable regression assertions.
        ui.transitions(ui.native(1))
        ui.SESSION = session
        with ui.display() as peer:
            require(peer, "install Xvfb or set XSERVER=Xwayland on a Wayland desktop")
            for scale in (1, 2):
                rows = ui.native(scale)
                if scale == 2:
                    ui.compare(scales[1], rows, "1x vs 2x", compare_frame=False)
                states = [row["state"] for row in rows]
                for i, s in enumerate(states):
                    require(s["lastStepHash"] == str(trace[s["tick"] - 1]), ("editor hash", scale, i))
                for i, tick, applied, progress, limit in (
                    (0, 7, 14, 112, None), (4, 8, 15, 0, 0), (11, 9, 16, 5, 5),
                    (16, 10, 17, 16, 16), (20, 11, 18, 16, None)):
                    s = states[i]
                    require((s["tick"], s["applied"], s["routes"][0]) ==
                            (tick, applied, [0, 1, False, progress, 0, 12 if i == 0 else 0, limit]),
                            ("editor route", scale, i))
                require(states[8]["notice"] == 6 and states[8]["draft"] == 17 and
                        states[8]["hint"] == "Speed must be 0-16. Route unchanged.", "missing rejection")
                for key in ("tick", "applied", "routes", "stops", "lastStepHash"):
                    require(states[4][key] == states[8][key], "rejected edit changed " + key)
                ui.desktop(scale, *peer)
                for attempt in range(2):
                    ui.compare(rows, ui.browser(scale, chrome), f"{scale}x Chromium run {attempt}")
                    ui.compare(rows, ui.native(scale, *peer), f"{scale}x X11 run {attempt}")
                scales[scale] = rows
                print(f"{scale}x software, Chromium and X11, {len(rows)} checkpoints, two launches",
                      file=sys.stderr, flush=True)
    save(out / "editor.json", dict(session=session, scales=scales))
    return dict(browser=run(chrome, "--version").decode().strip(), xserver=os.getenv("XSERVER", "Xvfb"),
                scales=[1, 2], checkpoints=1 + len(session), launchesPerScale=2,
                session=sha(HERE / "session.json"), evidence=sha(out / "editor.json"),
                hashes=[str(h) for h in trace[6:]], rejected=17)
