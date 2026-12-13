"""Shared public CLI client for the ochange and ovariant verification suites."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess


HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
RUN = TOOLS / "oproject/oproject"
MIGRATE = TOOLS / "omigrate"
FLAGS = ["--must-use", "--strict-borrows"]
BUDGET = 1024


def sha(data):
    return sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def tree(project):
    return {str(f.relative_to(project)): (f.stat().st_mode, f.read_bytes() if f.is_file() else None)
            for f in project.rglob("*")}


def check(*argv):
    return subprocess.run(argv, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=60).stdout


class Client:
    def __init__(self, work, source):
        self.app = shutil.copytree(source, work / "locked project")
        self.store = work / "private"
        self.lines = {}

    def call(self, *args, data=b"", error=None, measure=None, budget=BUDGET, store=None):
        original = tree(self.app)
        env = dict(os.environ, OCHANGE_DIR=str(store or self.store))
        p = subprocess.run([HERE / "ochange", *args], input=data, capture_output=True, env=env, timeout=90)
        assert p.returncode == (2 if error else 0) and not p.stderr, (args, p.stdout[:512], p.stderr)
        reply = json.loads(p.stdout)
        assert reply["ok"] is (not error) and p.stdout == encode(reply) + b"\n"
        if error or args[0] not in ("apply", "rollback"):
            assert original == tree(self.app), args
        if error:
            assert reply["error"]["code"] == error, (args, reply)
            assert len(p.stdout) <= 256
        if not error and args[0] in ("page", "show", "diagnostic"):
            assert reply["schema"] == "oil.change.page.v1" and len(p.stdout) <= budget
            key, index = {"page": ("snapshot", 2), "show": ("planSha256", 1),
                          "diagnostic": ("diagnosticSha256", 1)}[args[0]]
            assert reply[key] == args[index]
        else:
            assert reply["schema"] == "oil.change.v1" and len(p.stdout) <= 512
        if measure:
            self.lines.setdefault(measure, []).append(p.stdout)
        return reply

    def pages(self, *args, measure=None, budget=BUDGET):
        rows, text, parts = [], [], []
        extra = [] if budget == BUDGET else ["--budget", str(budget)]
        seen = set()
        while True:
            reply = self.call(*args, *extra, measure=measure, budget=budget)
            if "text" in reply:
                text.append(reply["text"])
            elif "fragment" in reply:
                parts.append(reply["fragment"])
                if not reply["more"]:
                    rows.append(json.loads("".join(parts)))
                    parts.clear()
            else:
                assert not parts
                rows.extend(reply["rows"])
            cursor = reply["next"]
            if cursor is None:
                assert not parts and not (text and rows)
                return "".join(text) if text else rows
            assert cursor not in seen
            seen.add(cursor)
            extra = ["--budget", str(budget), "--cursor", cursor]

    def report(self, key):
        path = self.store / (key + ".json")
        raw = path.read_bytes()
        assert sha(raw) == key and path.stat().st_mode & 0o777 == 0o600
        assert self.store.stat().st_mode & 0o777 == 0o700
        return json.loads(raw)
