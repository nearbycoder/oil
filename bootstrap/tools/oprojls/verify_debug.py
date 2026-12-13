"""Drive real DAP sessions, a native GDB child and independent oaddr lookups."""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import shutil
import signal
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
WORK = Path(sys.argv[1]).absolute()
HOST = sys.argv[2]


class Client:
    def __init__(self, proc, root):
        self.proc, self.root = proc, root
        self.seq = self.received = 0
        self.events = []
        self.pid = None

    def read(self):
        out = self.proc.stdout
        header = out.readline()
        assert header.startswith(b"Content-Length: ") and out.readline() == b"\r\n", header
        data = json.loads(out.read(int(header.split()[1])))
        self.received += 1
        assert data["seq"] == self.received, data
        if data["type"] == "event":
            self.events.append(data)
            if data["event"] == "process":
                self.pid = data["body"]["systemProcessId"]
        return data

    def request(self, command, success=True, **arguments):
        self.seq += 1
        msg = json.dumps(dict(type="request", seq=self.seq, command=command, arguments=arguments)).encode()
        self.proc.stdin.write(b"Content-Length: %d\r\n\r\n" % len(msg) + msg)
        self.proc.stdin.flush()
        response = self.read()
        while response["type"] == "event":
            response = self.read()
        assert response["request_seq"] == self.seq and response["command"] == command, response
        assert response["success"] == success, response
        return response.get("body", {}) if success else response["message"]

    def event(self, name):
        while True:
            for i, msg in enumerate(self.events):
                if msg["event"] == name:
                    return self.events.pop(i)["body"]
            assert self.read()["type"] == "event"

    def launch(self, entry=False):
        self.request("launch", stopOnEntry=entry)
        self.event("initialized")

    def stop(self, reason):
        stop = self.event("stopped")
        assert stop["reason"] == reason and stop["threadId"] == 1, stop
        result = self.request("stackTrace", threadId=1)
        assert result["totalFrames"] == len(result["stackFrames"])
        return result["stackFrames"]

    def path(self, name):
        return dict(path=str(self.root / name))


@contextmanager
def session(root, base=True, lock=None):
    sha = lock or sha256((root / "Oil.lock").read_bytes()).hexdigest()
    with subprocess.Popen([HERE / "odebug", root, "--lock-sha256", sha],
                          stdin=-1, stdout=-1, stderr=-1) as proc:
        client = Client(proc, root)
        try:
            capabilities = client.request("initialize", pathFormat="path", linesStartAt1=base, columnsStartAt1=base)
            assert capabilities["supportsConfigurationDoneRequest"] and capabilities["supportsBreakpointLocationsRequest"]
            yield client
            client.request("disconnect")
            out, err = proc.communicate(timeout=8)
            assert not out and not err and proc.returncode == 0, (proc.returncode, out, err)
            if client.pid:
                assert not Path(f"/proc/{client.pid}").exists(), "debuggee left running"
        finally:
            if proc.poll() is None:
                proc.terminate()


def counter():
    root = shutil.copytree(BOOT / "examples/project", WORK / "counter 🛢")
    main, stock = "src/main.oil", "vendor/stock/order.oil"
    files = [stock, "src/receipt.oil", main]
    seed = BOOT / "seeds" / ("oil-" + HOST)
    table, image = WORK / "counter.map", WORK / "counter.app"
    def run(*args):
        return subprocess.check_output(args, cwd=root)
    run(seed, "check", "--json", "--all", "--checked", *files)
    run(seed, "build", "--checked", "--map", table, *files, "-o", image)
    reader = [WORK / HOST, "--image", image]
    sources = [arg for path in files for arg in ("--source", path)]
    stamp = run(*reader, "--snapshot", *sources, table).decode().strip()
    native = json.loads(run(*reader, "--expect", stamp, *sources, "--json", "--break", stock, "9", table))
    expected, = native["breakpoints"]
    with session(root) as c:
        c.request("attach", success=False, processId=1)
        c.launch(entry=True)
        c.request("setBreakpoints", success=False, source=c.path("../foreign.oil"), breakpoints=[])
        c.request("evaluate", success=False, expression="arbitrary")
        points = c.request("setBreakpoints", source=c.path(stock), breakpoints=[
            dict(line=8), dict(line=9), dict(line=12, condition="false"), dict(line=10, column=1)])["breakpoints"]
        assert [bp["verified"] for bp in points] == [False, True, False, False]
        assert points[1]["instructionReference"] == expected["address"] and points[1]["column"] == 5
        c.request("configurationDone")
        first, = c.stop("entry")
        assert first["name"] == "main" and first["line"] == 4 and first["source"]["path"] == str(root / main)
        assert c.pid and c.request("threads")["threads"][0]["id"] == 1
        c.request("stepIn", threadId=1)
        current, caller = c.stop("breakpoint")
        assert current["name"] == "order" and current["instructionPointerReference"] == expected["address"]
        assert caller["name"] == "main" and caller["line"] == 4
        assert c.request("stackTrace", threadId=1, startFrame=1, levels=1)["stackFrames"] == [caller]
        assert c.request("scopes", success=False, frameId=first["id"]) == "stale_frame"
        arguments, info = c.request("scopes", frameId=current["id"])["scopes"]
        def values(scope):
            return {v["name"]: v["value"] for v in
                    c.request("variables", variablesReference=scope["variablesReference"])["variables"]}
        assert values(arguments) == {"stock": "20", "requested": "8"}
        assert values(info)["Build snapshot"] == stamp
        assert values(info)["Image SHA-256"] == sha256(image.read_bytes()).hexdigest()
        c.request("setBreakpoints", source=c.path(stock), breakpoints=[])
        c.request("next", threadId=1)
        assert c.stop("step")[0]["line"] == 10
        assert c.request("variables", success=False, variablesReference=info["variablesReference"]) == "stale_scope"
        c.request("stepOut", threadId=1)
        returned, = c.stop("step")
        assert returned["instructionPointerReference"] == caller["instructionPointerReference"]
        c.request("next", threadId=1)
        assert c.stop("step")[0]["line"] == 5
        c.request("continue", threadId=1)
        assert c.event("exited")["exitCode"] == 0
        c.event("terminated")
        stdout = "".join(e["body"]["output"] for e in c.events
                         if e["event"] == "output" and e["body"]["category"] == "stdout")
        assert stdout.encode() == run(image) == b"Remaining stock: 12\n"
    with session(root, lock="0"*64) as c:
        assert c.request("launch", success=False) == "stale_snapshot"
    with session(root) as c:
        c.request("launch", success=False, program=str(image))
    with session(root) as c:
        c.launch()
        assert c.request("setBreakpoints", success=False, source=c.path(stock), sourceModified=True,
                         breakpoints=[dict(line=9)]) == "stale_snapshot"
        c.event("terminated")
        assert not c.pid
    with session(root) as c:
        c.launch(entry=True)
        c.request("configurationDone")
        c.stop("entry")
        (root / stock).write_bytes((root / stock).read_bytes().replace(b"stock", b"STOCK", 1))
        assert c.request("stackTrace", success=False, threadId=1) == "stale_snapshot"
        c.event("terminated")
    print(HOST, "GDB counter breakpoints, verified return stack, arguments, stepping, output and stale state passed")


def fixture(name, source):
    root = WORK / name
    root.mkdir()
    (root / "Oil.pack").write_text("root app\npackage app\nsource app.oil\n")
    (root / "app.oil").write_bytes(source.encode())
    (root / "Oil.lock").write_bytes(subprocess.check_output([WORK / "pack", "lock", root]))
    return root


def streams():
    source = ('fn main() -> unit needs { native, stdout } {\r\n'
              '    write("🌱"); write("*stopped,reason=exited\\n"); process_exit(12)\r\n}\r\n')
    root = fixture("protocol", source)
    with session(root, base=False) as c:
        c.launch()
        path = c.path("app.oil")
        sites = c.request("breakpointLocations", source=path, line=1)["breakpoints"]
        assert [pt["column"] for pt in sites] == [4, 17, 52], sites
        bp, = c.request("setBreakpoints", source=path, breakpoints=[sites[1]])["breakpoints"]
        assert bp["verified"]
        c.request("configurationDone")
        frame, = c.stop("breakpoint")
        assert frame["line"] == 1 and frame["column"] == 17
        c.request("continue", threadId=1)
        assert c.event("exited")["exitCode"] == 12
        c.event("terminated")
        output = "".join(e["body"]["output"] for e in c.events
                         if e["event"] == "output" and e["body"]["category"] == "stdout")
        assert output == "🌱*stopped,reason=exited\n", output
    busy = fixture("pause", "fn main()->unit needs{stdout}{write(\"running\");while true {}}")
    with session(busy) as c:
        c.launch()
        c.request("configurationDone")
        while c.event("output")["category"] != "stdout":
            pass
        c.request("pause", threadId=1)
        assert c.stop("pause")[0]["name"] == "main"
        c.request("continue", threadId=1)
        c.request("terminate")
        c.event("terminated")
    rejected = fixture("rejected", "fn main() -> unit { print(42) }")
    with session(rejected) as c:
        assert "app.oil:" in c.request("launch", success=False)
        assert not c.pid
    print(HOST, "GDB UTF-16 inline sites, isolated child output, exit status, pause, termination and check failure passed")


def cleanup():
    root = fixture("cleanup", (HERE / "fixtures/readings.oil").read_text())
    with session(root) as c:
        c.launch()
        c.request("setBreakpoints", source=c.path("app.oil"), breakpoints=[dict(line=4)])
        c.request("configurationDone")
        frame, caller = c.stop("breakpoint")
        assert frame["name"] == "finish" and caller["name"] == "main"
        args, _ = c.request("scopes", frameId=frame["id"])["scopes"]
        arg, = c.request("variables", variablesReference=args["variablesReference"])["variables"]
        assert arg["name"] == "id" and arg["value"] == "7"
        c.request("continue", threadId=1)
        assert c.event("exited")["exitCode"] == 0
        output = "".join(e["body"]["output"] for e in c.events
                         if e["event"] == "output" and e["body"]["category"] == "stdout")
        assert output == "value 42\nclosed 7\n", output
    print(HOST, "GDB generic enum, interpolation and deferred cleanup breakpoint passed")


def scalar_arguments():
    root = fixture("scalars", """fn display(value: i8, active: bool, wide: u64) -> unit needs { stdout } {
    if active { print(wide) }
}
fn main() -> unit needs { stdout } {
    let value: i8 = -8;
    display(value, true, 18446744073709551615)
}
""")
    for skip in (False, True):
        with session(root) as c:
            c.request("launch", noDebug=skip, stopOnEntry=skip)
            c.event("initialized")
            bp, = c.request("setBreakpoints", source=c.path("app.oil"), breakpoints=[dict(line=2)])["breakpoints"]
            assert bp["verified"] != skip
            c.request("configurationDone")
            if not skip:
                frame, _ = c.stop("breakpoint")
                args, _ = c.request("scopes", frameId=frame["id"])["scopes"]
                values = c.request("variables", variablesReference=args["variablesReference"])["variables"]
                assert [(v["type"], v["value"]) for v in values] == [
                    ("i8", "-8"), ("bool", "true"), ("u64", "18446744073709551615")], values
                c.request("continue", threadId=1)
            assert c.event("exited")["exitCode"] == 0
    print(HOST, "GDB signed, boolean and full-width unsigned arguments and noDebug passed")


signal.alarm(90)
counter()
streams()
cleanup()
scalar_arguments()
