"""Rebuild BUILD-3 and check every application and test runner against a clean build."""

from dataclasses import dataclass, replace
from importlib import import_module
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from time import perf_counter_ns

from bench.selfhost import ARM, X64, archive, sha

oracle = import_module("bench.agent.edit-oracle.oracle")
fixtures, equal, describe = oracle.fixtures, oracle.equal, oracle.describe
PIN = "30b8e76928e721397e0a2051e360228cbec38d50"
SEED, FLAGS = oracle.SEED, oracle.FLAGS
FROZEN = oracle.HERE / "v0.2.0.json"
ENV = {"PATH": os.defpath, "LC_ALL": "C", "TMPDIR": tempfile.gettempdir(),
       "PYTHONDONTWRITEBYTECODE": "1"}
PHASES = ("clean", "cold", "first", "repeat")
STALE = ("stale-compiler", "stale-target", "stale-flags", "damaged")
EDITS = (*fixtures.EDITS[1:], *STALE)
JOBS = [f"{name}/{edit}" for name in fixtures.PROJECTS for edit in EDITS]


def execute(args, cwd, status=0, data=b""):
    p = subprocess.run(args, cwd=cwd, env=ENV, input=data, capture_output=True, timeout=30)
    equal((p.returncode, p.stderr), (status, b""), (args, p.stdout[:500]))
    return p.stdout


def prepare(root):
    """Build a fixed point and install it in the editor's private seed slot."""
    paths = {"bootstrap/oil.oil", "bootstrap/lib/ascii.oil", "bootstrap/targets/macos/sha256.oil",
             "bootstrap/tools/ocontext03/context03.py",
             "bootstrap/tools/opack/build.sh", "bootstrap/tools/obuild/build.sh",
             "bootstrap/tools/obuild/obuild", "bootstrap/tools/obuild/reuse.oil",
             "bootstrap/tools/ocheck/prepare.oil"}
    suite = []
    for folder, names in [("tools/oindex", "scan declarations buffer"),
                          ("lib/json", "strings parse navigation values"),
                          ("tools/oproject", "baseline suite")]:
        suite.extend(f"bootstrap/{folder}/{name}.oil" for name in names.split())
    paths.update(suite)
    paths.update(f"bootstrap/tools/opack/{name}.oil" for name in ("manifest", "order", "imports", "main"))
    archive(root, PIN, paths)
    archive(root, oracle.PIN, [SEED])
    seed = root / SEED
    release = describe(seed.read_bytes())
    equal(release, dict(bytes=313625, sha256="fd403784d217ab00fcf4ed60a5c6856694eb61b95d876a1178a4286945b2bc0e"),
          "v0.2.0 release seed")
    seed.chmod(0o700)
    seed.rename(root / "release")
    for compiler, output in ((root / "release", root / "stage1"), (root / "stage1", seed)):
        equal(execute([compiler, "build", "bootstrap/oil.oil", "-o", output, "--target", X64], root),
              b"", "self-build")
    equal(seed.read_bytes(), (root / "stage1").read_bytes(), "self-rebuild")
    archive(root / "refreshed", PIN, [SEED])
    equal(seed.read_bytes(), (root / "refreshed" / SEED).read_bytes(), "refreshed seed")
    (root / "bootstrap/tools/obuild/obuild").chmod(0o700)
    for name in ("obuild", "opack"):
        script = root / f"bootstrap/tools/{name}/build.sh"
        script.chmod(0o700)
        equal(execute([script, root / name, X64], root), b"", name)
    equal(execute([seed, "build", *suite, "-o", root / "suite", "--target", X64], root), b"", "suite")
    # Same ELF with a different compiler identity, as in the BUILD-3 verifier.
    shutil.copy(root / "obuild", root / "other")
    native = root / "other.native"
    native.write_bytes((root / "obuild.native").read_bytes() + b"revision")
    native.chmod(0o700)
    tools = (SEED, "obuild", "obuild.native", "opack", "suite", "other.native")
    return dict(revision=PIN, releaseRevision=oracle.PIN, releaseSeed=release,
                target=X64, flags=list(FLAGS), mapped=True, frozenSha256=sha(FROZEN.read_bytes()),
                tools={tool: describe((root / tool).read_bytes()) for tool in tools})


@dataclass
class Project:
    root: Path
    folder: Path
    paths: list
    snapshot: Path | None
    status: int
    flags: tuple = FLAGS
    target: str = X64
    launcher: str = "obuild"

    def build(self, parent=None):
        """None selects the direct compiler. Empty bytes select a cold obuild."""
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            out = Path(tmp)
            image, mapping, cache = out / "image", out / "map", out / "cache"
            entry = cache / "obuild.v1"
            sources = self.paths
            if parent is None:
                cmd = [self.root / SEED, "build"]
            else:
                cache.mkdir(mode=0o700)
                if parent:
                    entry.write_bytes(parent)
                cmd = [self.root / self.launcher, "build", "--cache-dir", cache]
                if self.snapshot:
                    sources = ["--snapshot", self.snapshot]
            cmd.extend([*self.flags, "--map", mapping, *sources, "-o", image, "--target", self.target])
            start = perf_counter_ns()
            p = subprocess.run(cmd, cwd=self.folder, env=ENV, stdin=subprocess.DEVNULL, capture_output=True)
            elapsed = perf_counter_ns() - start
            equal(p.returncode, self.status, (cmd, p.stderr, p.stdout[:200]))
            result = dict(exit=p.returncode, stderr=p.stderr.decode())
            saved = entry.read_bytes() if entry.exists() else b""
            stats = None
            if self.status:
                equal((p.stdout, bool(p.stderr)), (b"", True), "rejection")
                equal(any(os.path.lexists(f) for f in (image, mapping)), False, "published on rejection")
                equal(saved, parent or b"", "changed archive on rejection")
                equal(entry.exists(), bool(parent), "published empty archive")
            else:
                equal(p.stderr, b"", "build stderr")
                result.update(image=describe(image.read_bytes()), map=describe(mapping.read_bytes()))
                if self.target == X64:
                    result.update(run=dict(exit=0, stdout=execute([image], self.folder).decode()))
                if parent is not None:
                    report = json.loads(p.stdout)
                    stats = {k: report[k] for k in ("count", "eligible", "reused", "reusedBytes")}
                    key = report["cache"]["key"]
                    equal(report, dict(schema="oil.obuild.v1", ok=True, target=self.target,
                                       flags=list(self.flags), imageBytes=result["image"]["bytes"],
                                       cache=dict(key=key, published=True), **stats), "obuild report")
                    equal(bool(saved) and len(bytes.fromhex(key)) == 32, True, "archive publication")
                    equal(stats["count"] >= stats["eligible"] >= stats["reused"] >= 0, True, "reuse")
                    equal(bool(stats["reusedBytes"]), bool(stats["reused"]), "reused bytes")
                    stats.update(key=key)
            if parent is None:
                equal(p.stdout, b"", "clean stdout")
            return elapsed, result, stats, saved


def project(root, name, edit, frozen):
    folder = root / name / edit
    paths = fixtures.materialize(name, edit, folder)
    files, graph = fixtures.project(name, edit)
    equal(sha(files["Oil.lock"]), frozen["lockSha256"], "BUILD-1 lock")
    equal(fixtures.predecessor(edit), frozen["parent"], "BUILD-1 transition")
    raw = execute([root / "opack", "graph-locked", "."], folder)
    equal(sha(raw), frozen["graphSha256"], "BUILD-1 graph")
    equal(json.loads(raw), graph, "ordered input")
    packed = execute([root / "opack", "snapshot-locked", ".", "--manifest-digest"], folder)
    header = graph["manifestSha256"].encode() + b"  Oil.pack\n"
    equal(packed, header + b"".join(p.encode() + b"\0" + files[p] + b"\0" for p in paths) + b"\0",
          "ordered locked snapshot")
    snapshot = folder.with_suffix(".snapshot")
    snapshot.write_bytes(packed)
    status = frozen["buildExit"]
    check = json.loads(execute([root / SEED, "check", "--json", "--all", *FLAGS, *paths], folder, status))
    oracle.verify_check(check, files, paths, edit)
    equal(oracle.expected_rows(files, edit), frozen["tests"], "test locations")
    record = dict(parent=frozen["parent"], lock=frozen["lockSha256"], graph=sha(raw),
                  snapshot=sha(packed), check=check)
    return Project(root, folder, paths, snapshot, status), record


def test_runner(app, frozen, parent):
    """Run oproject's complete generated suite with the clean and cached compilers."""
    folder = app.folder.with_suffix(".suite")
    shutil.copytree(app.folder, folder)
    runner = replace(app, folder=folder, snapshot=None)
    suite = runner.root / "suite"
    entry = execute([suite, "prepare", *app.paths], folder).strip().decode()
    (folder / ".suite.oil").replace(folder / entry)
    _, clean, _, _ = runner.build()
    _, cached, stats, saved = runner.build(parent)
    equal(cached, clean, (folder, "test runner"))
    (folder / ".results").write_text(cached["run"]["stdout"])
    status = frozen["testExit"]
    raw = execute([suite, "results", *app.paths], folder, status, (folder / ".rows").read_bytes())
    rows = json.loads(raw)
    equal(rows, dict(schema="oil.test.v1", ok=not status, failed=status, passed=2-status,
                     tests=frozen["tests"], diagnostics=[]), (folder, "test identities and outcomes"))
    return dict(exit=status, report=rows, build=clean, reuse=stats), saved


def stale_entries(base, archive_bytes):
    """Use real archives with incompatible identities and one damaged checksum."""
    for label, case in [("stale-compiler", replace(base, launcher="other")),
                        ("stale-target", replace(base, target=ARM)),
                        ("stale-flags", replace(base, flags=FLAGS[:1]))]:
        _, clean, _, _ = case.build()
        _, cached, stats, saved = case.build(b"")
        equal(cached, clean, label)
        equal(stats["reused"], 0, label)
        equal(saved[:32] != archive_bytes[:32], True, label)
        yield label, saved
    yield "damaged", archive_bytes[:-1] + bytes([archive_bytes[-1] ^ 1])


def stale_lock(base, effect):
    folder = effect.folder.with_suffix(".stale")
    shutil.copytree(effect.folder, folder)
    shutil.copyfile(base.folder / "Oil.lock", folder / "Oil.lock")
    p = subprocess.run([base.root / "opack", "snapshot-locked", ".", "--manifest-digest"],
                       cwd=folder, env=ENV, capture_output=True, timeout=30)
    equal((p.returncode, p.stdout, p.stderr), (2, b"", b"opack: Oil.lock mismatch: clock.oil\n"),
          "stale lock must stop before compilation")
    return dict(exit=p.returncode, stderr=p.stderr.decode())


@dataclass
class Trial:
    app: Project
    initial: dict
    expected: dict

    def request(self, phase):
        elapsed, result, stats, archive_bytes = self.app.build(self.initial[phase])
        equal(result, self.expected["build"], (self.app.folder, phase))
        if phase != "clean":
            equal(stats, self.expected["reuse"][phase], phase)
            equal(sha(archive_bytes), self.expected["archives"][phase], phase)
        return elapsed


def audit(root):
    frozen = json.loads(FROZEN.read_bytes())["projects"]
    trials, evidence = {}, {}
    for name in fixtures.PROJECTS:
        records = evidence[name] = {}
        apps, archives = {}, {}
        base_suite = b""
        for edit in fixtures.EDITS:
            row = frozen[name][edit]
            app, record = project(root, name, edit, row)
            apps[edit], records[edit] = app, record
            _, clean, _, _ = app.build()
            record["build"] = clean
            if app.status:
                d, = record["check"]["diagnostics"]
                equal(clean["stderr"], f"{d['message']} {d['combinedByte']}\n", edit)
                record["tests"] = dict(exit=row["testExit"], blocked=True, discovered=row["tests"])
            else:
                equal(clean["run"]["stdout"], oracle.expected_stdout(name, edit), edit)
                equal(clean["image"]["bytes"], record["check"]["imageBytes"], edit)
                record["tests"], suite = test_runner(app, row, base_suite)
            if edit == "base":
                base_suite = suite
                _, result, stats, saved = app.build(b"")
                equal(clean, result, name)
                equal(stats["reused"], 0, "cold base")
                archives[edit] = saved
                record.update(archive=sha(saved), reuse=stats)
                continue
            parent = archives[row["parent"]]
            trials[f"{name}/{edit}"], archives[edit] = audit_trial(app, record, parent)
        equal(archives["failed"], archives["base"], "rollback parent")
        equal(records["rollback"]["build"], records["base"]["build"], "rollback")
        records["stale-lock"] = stale_lock(apps["base"], apps["effect"])
        for edit, entry in stale_entries(apps["base"], archives["base"]):
            # The effect edit normally reuses most of the tree. A stale hit is observable.
            record = records[edit] = dict(parent="base", edit="effect", build=records["effect"]["build"])
            trials[f"{name}/{edit}"], _ = audit_trial(apps["effect"], record, entry, stale=True)
            _, rejected, _, _ = apps["bad-effect"].build(entry)
            equal(rejected, records["bad-effect"]["build"], "rejected stale request")
            record["rejection"] = rejected
        equal(records["effect"]["reuse"]["first"]["reused"] > 0, True, "positive control")
    return trials, evidence


def audit_trial(app, record, parent, stale=False):
    initial = dict(clean=None, cold=b"", first=parent)
    record.update(archives=dict(parent=sha(parent)), reuse={})
    for phase in PHASES[1:]:
        _, result, stats, saved = app.build(initial[phase])
        equal(result, record["build"], (app.folder, phase))
        if stats:
            cold = record["reuse"].get("cold", stats)
            equal(stats["key"], cold["key"], (app.folder, phase, "snapshot key"))
            if phase == "cold" or (stale and phase == "first"):
                equal(stats["reused"], 0, (app.folder, phase, "expected miss"))
            if phase == "repeat":
                equal(stats["reused"], stats["eligible"], (app.folder, phase))
        record["reuse"][phase] = stats
        record["archives"][phase] = sha(saved)
        if phase == "first":
            initial["repeat"] = saved
    return Trial(app, initial, record), initial["repeat"]
