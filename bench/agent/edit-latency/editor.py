"""Drive the public AGENT-4 stdio protocol and compare every version to a direct check."""

from contextlib import contextmanager
import json
from pathlib import Path
import signal
import statistics
import subprocess
import tempfile
from time import perf_counter_ns

from bench.agent.regression import compare
from bench.selfhost import archive, sha
from .builds import ENV, FLAGS, FROZEN, SEED, equal, fixtures, project
from .run import digest, shuffled

PIN = "a1c6d38fc272f218980cb52c56f2917d29bed442"
TOOLS = Path("bootstrap/tools/oprojls")
FILES = ["oprojls", "positions.py", "project.py", "server.py"]
ROUNDS, WARMUPS = 60, 2
# A document overlay cannot add or remove locked packages. The undo of
# 'failed' is the entire frozen 'rollback' transition.
EDITS = [e for e in fixtures.EDITS if e not in ("base", "dependency", "delete", "rollback")]


def prepare(root):
    archive(root, PIN, [str(TOOLS / name) for name in FILES])
    (root / TOOLS / "oprojls").chmod(0o700)
    return dict(revision=PIN, files={name: sha((root / TOOLS / name).read_bytes()) for name in FILES})


def schedule(name):
    return [shuffled(EDITS, name, i) for i in range(-WARMUPS, ROUNDS)]


def design():
    return dict(rounds=ROUNDS, warmups=WARMUPS, encoding="utf-8", edits=EDITS,
                scheduleSha256=digest({n: schedule(n) for n in fixtures.PROJECTS}))


def frame(method, params, **fields):
    body = json.dumps(dict(jsonrpc="2.0", method=method, params=params, **fields),
                      ensure_ascii=False, separators=(",", ":")).encode()
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


def read(stream):
    length = stream.readline()
    if not length.startswith(b"Content-Length: ") or stream.readline() != b"\r\n":
        raise ValueError(f"invalid LSP header: {length!r}")
    msg = json.loads(stream.read(int(length.split()[1])), object_pairs_hook=compare.unique_keys)
    equal(msg["jsonrpc"], "2.0", "JSON-RPC")
    return msg


def diagnostics(report):
    grouped = {}
    for d in report["diagnostics"]:
        # The diagnostic points in this corpus all start on an ASCII token.
        start = dict(line=d["line"]-1, character=d["column"]-1)
        span = dict(start=start, end=dict(start, character=d["column"]))
        grouped.setdefault(d["file"], []).append(dict(range=span, severity=1, code=d["code"],
                                                       source="oil", message=d["message"], data=d))
    return grouped


class Client:
    def __init__(self, proc, base):
        self.proc = proc
        self.uris = {p: (base.folder / p).as_uri() for p in base.paths}
        self.versions = {}
        self.published = set()
        self.sequence = 0

    def send(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def request(self, method, params=None):
        self.sequence += 1
        self.send(frame(method, params or {}, id=self.sequence))
        msg = read(self.proc.stdout)
        equal(msg.get("id"), self.sequence, (method, msg))
        return msg["result"]

    def update(self, path, text, check, opening=False):
        version = self.versions.get(path, 0) + 1
        self.versions[path] = version
        doc = dict(uri=self.uris[path], version=version)
        if opening:
            doc.update(languageId="oil", text=text)
            packet = frame("textDocument/didOpen", dict(textDocument=doc))
        else:
            packet = frame("textDocument/didChange", dict(textDocument=doc, contentChanges=[dict(text=text)]))
        events = {}
        signal.alarm(30)
        start = perf_counter_ns()
        self.send(packet)
        while True:
            msg = read(self.proc.stdout)
            equal(msg.get("method"), "textDocument/publishDiagnostics", msg)
            event = msg["params"]
            uri = event["uri"]
            if uri in events:
                raise ValueError("duplicate diagnostic publication")
            events[uri] = event
            if uri == doc["uri"]:
                equal(event["version"], version, "diagnostic version")
                break
        elapsed = perf_counter_ns() - start

        # The changed URI is acknowledged last. Check diagnostics on other
        # documents and their clears as well as the complete headless report.
        grouped = diagnostics(check)
        expected = {}
        for p in self.published | grouped.keys() | {path}:
            uri = self.uris[p]
            expected[uri] = dict(uri=uri, diagnostics=grouped.get(p, []))
            if p in self.versions:
                expected[uri]["version"] = self.versions[p]
        equal(events, expected, (path, version))
        self.published = set(grouped)
        equal(self.request("oil/check"), check, (path, version, "whole project"))
        return elapsed


@contextmanager
def session(base):
    def expired(*_):
        raise TimeoutError("oprojls did not respond")

    command = [base.root / TOOLS / "oprojls", base.folder, *FLAGS]
    with subprocess.Popen(command, stdin=-1, stdout=-1, stderr=-1, env=ENV) as proc:
        client = Client(proc, base)
        previous = signal.signal(signal.SIGALRM, expired)
        try:
            signal.alarm(30)
            caps = dict(general=dict(positionEncodings=["utf-8"]))
            ready = client.request("initialize", dict(capabilities=caps))
            equal(ready["capabilities"]["positionEncoding"], "utf-8", "position encoding")
            client.send(frame("initialized", {}))
            yield client
            equal(client.request("shutdown"), None, "shutdown")
            client.send(frame("exit", None))
            equal(proc.communicate(timeout=10), (b"", b""), "editor trailing output")
            equal(proc.returncode, 0, "editor exit")
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
            if proc.poll() is None:
                proc.kill()


def intermediate(base, files):
    """Check partial multi-file overlays outside the measured session."""
    with tempfile.TemporaryDirectory(dir=base.root) as tmp:
        for p in base.paths:
            (Path(tmp) / p).write_bytes(files[p])
        cmd = [base.root / SEED, "check", "--json", "--all", *FLAGS, *base.paths]
        p = subprocess.run(cmd, cwd=tmp, capture_output=True, env=ENV, timeout=30)
        result = json.loads(p.stdout)
        equal((p.returncode, p.stderr), (0 if result["ok"] else 2, b""), "intermediate check")
        return result


def trace(root, name, frozen):
    base, before = project(root, name, "base", frozen["base"])
    initial = fixtures.project(name, "base")[0]
    audit = {"base": dict(lock=before["lock"], check=before["check"])}
    scripts = {}
    for edit in EDITS:
        _, final = project(root, name, edit, frozen[edit])
        files = fixtures.project(name, edit)[0]
        equal(files["Oil.pack"], initial["Oil.pack"], edit)
        paths = [p for p in base.paths if files[p] != initial[p]]
        state, checks = initial.copy(), [before["check"]]
        for p in paths[:-1]:
            state[p] = files[p]
            checks.append(intermediate(base, state))
        checks.append(final["check"])
        audit[edit] = dict(lock=final["lock"], paths=paths, checks=checks[1:])
        forward = [(f"{edit}/{p}", p, files[p].decode(), checks[i+1]) for i, p in enumerate(paths)]
        undo = [(f"undo/{edit}/{p}", p, initial[p].decode(), checks[i]) for i, p in enumerate(paths)]
        scripts[edit] = [*forward, *reversed(undo)]
    equal(frozen["rollback"]["lockSha256"], before["lock"], "rollback")
    return base, audit, scripts


def exercise(root, collect):
    frozen = json.loads(FROZEN.read_bytes())["projects"]
    audit, samples = {}, {}
    for name in fixtures.PROJECTS:
        base, evidence, scripts = trace(root, name, frozen[name])
        audit[name] = evidence
        durations = samples[name] = {k: [] for steps in scripts.values() for k, *_ in steps}
        original = fixtures.project(name, "base")[0]
        with session(base) as client:
            for p in sorted({p for steps in scripts.values() for _, p, *_ in steps}):
                client.update(p, original[p].decode(), evidence["base"]["check"], opening=True)
            for order in schedule(name) if collect else [EDITS]:
                for edit in order:
                    for key, p, text, check in scripts[edit]:
                        durations[key].append(client.update(p, text, check))
        equal({p.name: p.read_bytes() for p in base.folder.iterdir()}, original, "unchanged project")
    return audit, samples


def latency(values):
    p95 = sorted(values)[(95 * len(values) - 1) // 100]
    return dict(requests=len(values), medianNs=statistics.median(values), p95Ns=p95,
                maxNs=max(values), targetMet=p95 < 50_000_000)


def summarize(samples):
    equal(set(samples), set(fixtures.PROJECTS), "editor projects")
    out = {}
    for name, sample in samples.items():
        base = fixtures.project(name, "base")[0]
        groups = {}
        for edit in EDITS:
            files = fixtures.project(name, edit)[0]
            groups[edit] = [f"{edit}/{p}" for p in base if p.endswith(".oil") and files[p] != base[p]]
        forward = sum(groups.values(), [])
        equal(set(sample), set(forward + ["undo/" + k for k in forward]), "editor changes")
        for values in sample.values():
            compare.check_times(values, WARMUPS + ROUNDS, name)

        def pool(keys):
            return latency([v for k in keys for v in sample[k][WARMUPS:]])

        groups["rollback"] = ["undo/" + groups["failed"][0]]
        out[name] = dict(edits={k: pool(keys) for k, keys in groups.items()},
                         changes=pool(forward + groups["rollback"]),
                         singleDocument=pool([g[0] for g in groups.values() if len(g) == 1]),
                         includingResets=pool(sample))
    return out
