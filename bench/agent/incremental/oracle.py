"""Expected Oil reports computed from the fixtures, independent of both invocations."""

import hashlib
import json
import re
from pathlib import Path

from .cases import APP, BILL, EXACT, PACK, REMAINING, RENAMED, SHORT, SOURCES, VENDOR

ROOT = Path(__file__).resolve().parents[3]
PROJECT = ROOT / "bootstrap/examples/project"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(actual, expected, label):
    # Keep booleans distinct from counts.
    if json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError(f"{label}: expected {expected!r}, got {actual!r}")


def snapshots(steps):
    files = {path: (PROJECT / path).read_bytes() for path in (PACK, *SOURCES)}
    lock = (PROJECT / "Oil.lock").read_bytes()
    if lock != make_lock(files):
        raise ValueError("example lock does not match its sources")
    for step in steps:
        files = files.copy()
        for path, old, new in step.edits:
            require(files[path].count(old.encode()), 1, f"{step.name} edit in {path}")
            files[path] = files[path].replace(old.encode(), new.encode())
        expected = make_lock(files)
        refresh = step.stage != "pack" and lock != expected
        if refresh:
            lock = expected
        yield step, files, lock, refresh


def make_lock(files):
    return "".join(f"{sha(data)}  {path}\n" for path, data in files.items()).encode()


def position(files, path, token):
    data = files[path]
    byte = data.index(token.encode())
    return dict(file=path, byte=byte, line=1 + data.count(b"\n", 0, byte),
                column=byte - data.rfind(b"\n", 0, byte))


def errors(files):
    diagnostics = []
    for path, token, code, message in [
        (VENDOR, "missing()", "name", "unknown function"),
        (APP, "allowance", "range", "return outside declared range"),
    ]:
        if token.encode() in files[path]:
            pos = position(files, path, token)
            base = sum(len(files[p]) + 1 for p in SOURCES[:SOURCES.index(path)])
            diagnostics.append(dict(**pos, combinedByte=base + pos["byte"], code=code, message=message))
    return diagnostics


def outcome(step, files, *, full=False):
    def project(status, stage, **fields):
        return dict(exit=status, report=dict(schema="oil.project.v1", command="test", locked=True,
                    target="linux-x64", ok=status == 0, stage=stage, **fields))

    if step.stage == "pack":
        return project(2, "pack", message="opack: Oil.lock mismatch: Oil.pack")
    if step.stage == "check":
        check = dict(schema="oil.check.v1", ok=False, diagnostics=errors(files)[:1])
        return project(2, "check", message="compiler rejected project", checkTarget="linux-x64", check=check)
    extra = {}
    if step.stage == "discover":
        if not full:
            return project(1, "discover", message=f"unknown test: {REMAINING}")
        lost = dict(ok=False, required=3, discovered=3, missing=[dict(name=REMAINING, file=APP)],
                    added=[dict(name=RENAMED, file=APP)])
        return project(1, "baseline", baseline=lost, message="required tests are missing or no longer runnable")
    if full and step.guard:
        extra["baseline"] = dict(ok=True, required=3, discovered=3, missing=[], added=[])

    rows = []
    app_test = RENAMED if RENAMED in step.only else REMAINING
    for name, path in ((EXACT, VENDOR), (SHORT, BILL), (app_test, APP)):
        if not full and name not in step.only:
            continue
        row = dict(name=name, **position(files, path, name), ok=True)
        if step.invalid and name == RENAMED:
            row.update(ok=False, diagnostic=dict(code="E080",
                       message="expected a pure test with no parameters returning bool"))
        elif name in step.failed:
            row.update(ok=False, diagnostic=dict(code="E081", message="test returned false"))
        rows.append(row)
    passed = sum(row["ok"] for row in rows)
    failed = len(rows) - passed
    suite = dict(schema="oil.test.v1", ok=not failed, passed=passed,
                 failed=failed, tests=rows, diagnostics=[])
    if not full:
        suite["partial"] = True
    return project(int(bool(failed)), "test", suite=suite, **extra)


class History:
    """Track both caches by expected input equivalence, never by observed hits."""

    def __init__(self):
        self.snapshots = {}
        self.checked = set()
        self.runners = {}

    def verify(self, step, lock, cache):
        if step.stage in ("pack", "discover"):
            require(cache, None, step.name)
            return
        if not cache or not re.fullmatch("[0-9a-f]{64}", cache["key"]):
            raise ValueError(f"{step.name}: missing snapshot key")
        identity = (lock, step.only)
        key = cache["key"]
        if identity not in self.snapshots and key in self.snapshots.values():
            raise ValueError(f"{step.name}: snapshot key reused across distinct inputs")
        expected = dict(key=self.snapshots.setdefault(identity, key), hit=identity in self.checked)
        if step.stage == "test":
            self.checked.add(identity)
            if not step.invalid:
                runner = cache["runner"]["key"]
                if not re.fullmatch("[0-9a-f]{64}", runner):
                    raise ValueError(f"{step.name}: malformed runner key")
                if step.reuse is None and runner in self.runners.values():
                    raise ValueError(f"{step.name}: stale runner key")
                wanted = self.runners[step.reuse] if step.reuse else runner
                expected["runner"] = dict(key=wanted, hit=bool(step.reuse))
                self.runners[step.name] = wanted
        require(cache, expected, f"{step.name} cache")
