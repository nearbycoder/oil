"""Compare emitted images, maps, failures and real project runners to fresh builds."""
import hashlib
from importlib import import_module, util
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
projects = import_module("bench.agent.project-graph.projects")
BOTH = ("--must-use", "--strict-borrows")
BASE = b"""fn leaf()->u64{7}
fn other()->u64{5}
fn middle()->u64{wrap_add(leaf(),1)}
fn root()->u64{middle()}
fn main()->unit needs{stdout}{print(wrap_add(root(),other()))}
"""


def execute(command, cwd, status=0, data=b"", **env):
    proc = subprocess.run(command, cwd=cwd, env={**os.environ, **env}, input=data,
                          capture_output=True, timeout=30)
    assert proc.returncode == status, (command, proc.returncode, proc.stderr, proc.stdout[:200])
    return proc


def read(path):
    return path.read_bytes() if path.exists() else None


class Builds:
    def __init__(self, tmp, target, runner):
        self.tmp = tmp
        self.target = target
        self.runner = runner
        self.tool = tmp / f"obuild-{target}"
        self.clean = tmp / f"oil-{target}"
        self.total = 0

    def pair(self, project, paths, cache, flags=BOTH, *, reject=False, mapped=True,
             packed=False, target=None, expected=None):
        """Use fresh output paths even on hits. Keep the command and file labels identical."""
        self.total += 1
        dest = Path(tempfile.mkdtemp(dir=self.tmp))
        entry = cache / "obuild.v1"
        old = read(entry)
        inputs = paths
        if packed:
            stream = execute([self.tmp / "opack", "snapshot-locked", ".", "--manifest-digest"],
                             project).stdout
            snapshot = dest / "snapshot"
            snapshot.write_bytes(stream)
            inputs = ["--snapshot", snapshot]
        target = target or self.target
        status = 2 if reject else 0
        image, rebuilt = dest / "clean", dest / "rebuilt"
        source_map, replay_map = dest / "clean.map", dest / "rebuilt.map"
        direct = [*self.runner, self.clean, "build", *flags]
        cached = [self.tool, "build", "--cache-dir", cache, *flags]
        if mapped:
            direct.extend(["--map", source_map])
            cached.extend(["--map", replay_map])
        direct.extend([*paths, "-o", image, "--target", target])
        cached.extend([*inputs, "-o", rebuilt, "--target", target])
        oracle = execute(direct, project, status)
        result = execute(cached, project, status, OBUILD_RUNNER="".join(self.runner))
        assert oracle.stderr == result.stderr, (direct, oracle.stderr, result.stderr)
        assert not oracle.stdout
        if reject:
            assert not result.stdout and result.stderr
            assert all(not path.exists() for path in (image, rebuilt, source_map, replay_map))
            assert read(entry) == old
            return
        stats = json.loads(result.stdout)
        assert stats["schema"] == "oil.obuild.v1" and stats["ok"]
        assert stats["target"] == target and stats["flags"] == list(flags)
        assert stats["count"] >= stats["eligible"] >= stats["reused"] >= 0
        assert bool(stats["reusedBytes"]) == bool(stats["reused"])
        assert stats["imageBytes"] == image.stat().st_size
        assert image.read_bytes() == rebuilt.read_bytes(), cached
        if mapped:
            assert source_map.read_bytes() == replay_map.read_bytes(), cached
        else:
            assert not source_map.exists() and not replay_map.exists()
        if target == self.target:
            fresh = execute([*self.runner, image], dest)
            replay = execute([*self.runner, rebuilt], dest)
            assert (fresh.stdout, fresh.stderr) == (replay.stdout, replay.stderr)
            if expected is not None:
                assert fresh.stdout == expected, (cached, fresh.stdout, expected)
            stats["output"] = replay.stdout
        return stats


def controls(builds, work, flags):
    cache = work / "cache"
    archive = cache / "obuild.v1"

    def run(data=BASE, **options):
        (work / "main.oil").write_bytes(data)
        return builds.pair(work, ["main.oil"], cache, flags, **options)

    initial = run(expected=b"13\n")
    assert initial["reused"] == 0
    warm = run()
    assert warm["reused"] == 4 and warm["cache"] == initial["cache"]
    # One leaf and two transitive callers must miss despite a stable PC.
    changed = BASE.replace(b"{7}", b"{9}")
    one = run(changed, expected=b"15\n")
    assert one["reused"] == 1 and one["cache"]["key"] != initial["cache"]["key"]
    assert run(changed)["reused"] == 4
    assert run(b"// shifted UTF-8 \xc3\x85\n" + changed)["reused"] == 4
    assert run(BASE)["reused"] == 1
    for bad in (b"needs{stdout}{7}", b"{unknown()}", b"{1/0}", b"{true}", b"{root()}"):
        run(BASE.replace(b"{7}", bad), reject=True)
    assert run()["reused"] == 4
    # A larger first body moves every successor. No relocation is attempted.
    assert run(BASE.replace(b"{7}", b"{wrap_add(7,3)}"))["reused"] == 0
    bounded = BASE.replace(b"leaf()->u64{7}", b"leaf()->u64[1..=9]{7}").replace(
        b"wrap_add(leaf(),1)", b"21/leaf()")
    run(bounded)
    assert run(bounded)["reused"] == 4
    run(bounded.replace(b"[1..=9]", b"[0..=9]"), reject=True)
    constrained = BASE.replace(b"leaf()->u64{7}", b"leaf(x:u64)->u64{x}").replace(
        b"leaf(),1", b"leaf(7),1")
    run(constrained)
    run(constrained.replace(b"x:u64", b"x:u64[0..=5]"), reject=True)
    # A speculative forward attempt must not publish or count a body.
    forward = b"fn f()->u64{g()}fn g()->u64{5}fn main()->unit needs{stdout}{print(f())}"
    run(forward)
    assert run(forward, expected=b"5\n")["reused"] == 2
    assert run(mapped=False)["reused"] == 0
    assert run(mapped=False)["reused"] == 4
    assert run()["reused"] == 0
    assert run()["reused"] == 4
    saved = archive.read_bytes()
    for corrupt in (saved[:-1], bytes(64) + saved[64:], saved[:-1] + bytes([saved[-1] ^ 1])):
        archive.write_bytes(corrupt)
        assert run()["reused"] == 0
    # Exercise the inner proof separately from the SHA-256 envelope. Each
    # stale field must force a real recompile of the first body and callers.
    for field in range(15):
        data = bytearray(saved[64:])
        data[72 + field * 8] ^= 1
        key = saved[:32]
        archive.write_bytes(key + hashlib.sha256(key + data).digest() + data)
        assert run()["reused"] == 1, field
    other = "linux-arm64" if builds.target == "linux-x64" else "linux-x64"
    assert run(target=other)["reused"] == 0
    assert run()["reused"] == 0
    # Out-of-budget inputs and on-demand imports take the normal cold path.
    assert not run(BASE + b" " * 524288)["cache"]["published"]
    (work / "lib.oil").write_bytes(b"fn leaf()->u64{7}")
    assert not run(b"use lib;\n" + BASE.split(b"\n", 1)[1])["cache"]["published"]
    # A change in the same path to a source carrying a strict loan summary.
    strict = (b"fn put()->unit needs{native}{let x=put_cell(2,42);}" + BASE)
    run(strict)
    assert run(strict)["reused"] == 4

    # Keep the explicit path list fixed and change only a resolved use edge.
    paths = ["left.oil", "right.oil", "main.oil"]
    for name, value in (("left", 1), ("right", 2)):
        (work / (name + ".oil")).write_text(
            f"private fn local()->u64{{{value}}}fn {name}()->u64{{local()}}")
    main = work / "main.oil"
    main.write_text("use left;fn main()->unit needs{stdout}{print(left());print(right())}")
    builds.pair(work, paths, cache, flags)
    assert builds.pair(work, paths, cache, flags)["reused"] == 4
    main.write_text(main.read_text().replace("use left;", "use right;"))
    assert builds.pair(work, paths, cache, flags)["reused"] == 0
    assert builds.pair(work, paths, cache, flags)["reused"] == 4
    assert builds.pair(work, paths[::-1], cache, flags)["reused"] == 0
    main.write_text(main.read_text().replace("print(left())", "print(local())"))
    builds.pair(work, paths[::-1], cache, flags, reject=True)


# Kill the actual launcher immediately before or after its atomic replacement.
# This hook lives in the tests. The compiler has already produced both outputs.
INTERRUPT = """
import os, runpy, signal, sys
replace = os.replace
def interrupted(src, dst):
    if os.environ["STOP"] == "after":
        replace(src, dst)
    os.kill(os.getpid(), signal.SIGKILL)
os.replace = interrupted
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def launcher(builds, work):
    """Keep documented spellings, attached arguments and exact options."""
    for command in ([], ["serve"], ["build"]):
        assert b"usage:" in execute([builds.tool, *command, "--help"], work).stdout
    for args in (["build", "--cache-dir"], ["serve", "--cache-dir", "cache"],
                 ["build", "--target", "x64"], ["serve", "--check"],
                 ["build", "--cache-dir=cache", "--snapshot", "s", "main.oil", "-o", "app"]):
        bad = execute([builds.tool, *args], work, 2)
        assert bad.stderr and not bad.stdout
    assert not list(work.iterdir())
    (work / "main.oil").write_bytes(BASE)
    (work / "maps").mkdir()
    execute([*builds.runner, builds.clean, "build", *BOTH, "--map", "clean.map",
             "main.oil", "-o", "clean", "--target", builds.target], work)
    good = execute([builds.tool, "build", "--cache-dir=cache", *reversed(BOTH),
                    "--map=maps/app.map", "main.oil", "-oapp=test", "--target=" + builds.target],
                   work, OBUILD_RUNNER="".join(builds.runner))
    assert not good.stderr and json.loads(good.stdout)["flags"] == list(BOTH)
    assert (work / "clean").read_bytes() == (work / "app=test").read_bytes()
    assert (work / "clean.map").read_bytes() == (work / "maps/app.map").read_bytes()
    assert not list(work.rglob(".obuild-*"))


def publication(builds, work):
    cache = work / "cache"
    entry = cache / "obuild.v1"
    source = work / "main.oil"
    source.write_bytes(BASE)
    builds.pair(work, ["main.oil"], cache)
    old = entry.read_bytes()
    source.write_bytes(BASE.replace(b"{7}", b"{8}"))
    for stop in ("before", "after"):
        image, source_map = work / stop, work / (stop + ".map")
        args = [builds.tool, "build", "--cache-dir", cache, *BOTH, "--map", source_map,
                "main.oil", "-o", image]
        execute([sys.executable, "-IB", "-c", INTERRUPT, *args], work, -signal.SIGKILL,
                STOP=stop, OBUILD_RUNNER="".join(builds.runner))
        assert image.is_file() and source_map.is_file()
        assert (entry.read_bytes() == old) == (stop == "before")
        count = builds.pair(work, ["main.oil"], cache, expected=b"14\n")["reused"]
        assert count == (1 if stop == "before" else 4)
        preserved = (image.read_bytes(), source_map.read_bytes(), entry.read_bytes())
        execute(args, work, 2)
        assert (image.read_bytes(), source_map.read_bytes(), entry.read_bytes()) == preserved
        entry.write_bytes(old)
    # Change the actual compiler bytes while retaining the path and behavior.
    native = Path(str(builds.tool) + ".native")
    data = native.read_bytes()
    try:
        native.write_bytes(data + b"revision")
        assert builds.pair(work, ["main.oil"], cache)["reused"] == 0
    finally:
        native.write_bytes(data)
    assert builds.pair(work, ["main.oil"], cache)["reused"] == 0
    for flags in ((), BOTH[:1], BOTH[1:], BOTH):
        assert builds.pair(work, ["main.oil"], cache, flags)["reused"] == 0
    # A locked project and an explicit file list never share a generation.
    # The manifest is part of a project's identity even for a comment edit.
    pack = builds.tmp / "opack"
    for comment in ("", "# changed\n"):
        (work / "Oil.pack").write_text(comment + "root app\npackage app\n  source main.oil\n")
        (work / "Oil.lock").write_bytes(execute([pack, "lock", "."], work).stdout)
        for hits in (0, 4):
            assert builds.pair(work, ["main.oil"], cache, packed=True)["reused"] == hits
    snapshot = execute([pack, "snapshot-locked", ".", "--manifest-digest"], work).stdout
    old = entry.read_bytes()
    for bad in (snapshot[:-1], snapshot.replace(b"main.oil", b"../escape.oil")):
        (work / "invalid").write_bytes(bad)
        execute([builds.tool, "build", "--cache-dir", cache, "--snapshot", "invalid",
                 "-o", "invalid-app"], work, 2)
        assert not (work / "invalid-app").exists() and entry.read_bytes() == old
    for data, flag in ((b"fn main()->unit{let lost=ok(1);}", BOTH[:1]),
                       ((ROOT / "bootstrap/tests/strict-spans/overlap.oil").read_bytes(), BOTH[1:])):
        source.write_bytes(data)
        builds.pair(work, ["main.oil"], cache, ())
        builds.pair(work, ["main.oil"], cache, flag, reject=True)


# Simulate a concurrent owner winning the image link after our map link.
# The map has to be undone, and neither parent may advance.
RACE = """
import os, runpy, sys
link = os.link
def publish(src, dst):
    if os.path.basename(dst) == "claimed":
        with open(dst, "xb") as handle:
            handle.write(b"other")
    link(src, dst)
os.link = publish
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def failed_publication(builds, work):
    flags = ("--checked",)
    sources = ["main.oil"]
    source = work / sources[0]
    source.write_bytes(BASE)
    cache = work / "cache"
    entry = cache / "obuild.v1"
    builds.pair(work, sources, cache, flags)
    old = entry.read_bytes()
    launch = [sys.executable, "-IB", "-c", RACE, builds.tool]
    claimed = work / "claimed"
    mapping = work / "claimed.map"
    execute([*launch, "build", "--cache-dir", cache, *flags, "--map", mapping,
             *sources, "-o", claimed], work, 2, OBUILD_RUNNER="".join(builds.runner))
    assert not mapping.exists() and claimed.read_bytes() == b"other" and entry.read_bytes() == old
    claimed.unlink()
    with Worker(builds, flags, launch=launch) as worker:
        parent = worker.pair(work, sources, ordered=True)
        source.write_bytes(BASE.replace(b"{7}", b"{9}"))
        failed = worker.send(dict(worker.request, output=str(claimed), map=str(mapping),
                                  sources=[["main.oil", hashlib.sha256(source.read_bytes()).hexdigest()]]))
        assert failed["status"] == 2 and "claimed" in failed["stderr"]
        assert not mapping.exists() and claimed.read_bytes() == b"other"
        source.write_bytes(BASE)
        recovered = worker.pair(work, sources, ordered=True)
        assert recovered["parent"] == parent["key"] == recovered["key"]
        assert recovered["reusedTokens"] == 0 and recovered["reused"] == parent["eligible"]
        assert worker.pair(work, sources, ordered=True)["reusedTokens"]
    assert not list(work.glob(".obuild-*")) and not list(cache.glob(".obuild-*"))


def development_examples(builds, work):
    """The same worker can switch among current 0.4 declarations and layouts."""
    root = ROOT / "bootstrap/tests"
    if not (root / "native-enums").is_dir():
        return
    names = ("native-enums/pass/inference", "native-cleanup/values", "native-interpolation/tickets")
    flags = ("--checked",)
    paths = ["main.oil"]
    with Worker(builds, flags) as worker:
        for name in names:
            source = (root / (name + ".oil")).read_bytes()
            expected = (root / (name + ".out")).read_bytes()
            for text in (source, b"// moved\n" + source):
                (work / "main.oil").write_bytes(text)
                builds.pair(work, paths, work / "cache", flags, expected=expected)
                assert worker.pair(work, paths, ordered=True)["output"] == expected


def frames(builds, work):
    flags = ("--checked",)
    name = "main.oil"
    source = work / name
    # The state, label metadata and text length occupy 32 bytes.
    limit = 4096 - 32 - len(name) - 1
    with Worker(builds, flags) as worker:
        def child():
            pid = worker.proc.pid
            children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
            assert len(children) == 1
            return children[0]

        def build(labels):
            return worker.pair(work, labels, ordered=True)

        source.write_bytes(BASE.ljust(limit))
        first = build([name])
        pid = child()
        source.write_bytes(BASE.ljust(limit + 1))
        following = build([name])
        assert following["parent"] == first["key"] and following["reused"] == first["eligible"]
        source.write_bytes(BASE)
        helper = work / "helper.oil"
        helper.write_bytes(b"fn value()->u64 { 5 }")
        for paths in ([name, helper.name], [helper.name, name], [name]):
            cold = build(paths)
            assert cold["parent"] is None and not cold["reusedTokens"] and not cold["reused"]
            warm = build(paths)
            assert warm["reusedTokens"] and warm["parent"] == cold["key"]
            assert child() == pid
        # Timestamps and sizes alone cannot authorize stale source.
        request = dict(worker.request, output=str(work / "x"), map=str(work / "x.map"))
        info = source.stat()
        source.write_bytes(BASE.replace(b"{7}", b"{8}"))
        os.utime(source, ns=(info.st_atime_ns, info.st_mtime_ns))
        assert "SHA-256 mismatch" in worker.send(request)["stderr"]
        assert not (work / "x").exists() and not (work / "x.map").exists()
        source.write_bytes(BASE)
        assert build([name])["parent"] == warm["key"] and child() == pid
        # A fresh unmapped worker stages in this directory. Removing
        # the whole directory must still allow a sealed-parent restart.
        with tempfile.TemporaryDirectory(dir=work) as ephemeral:
            req = dict(worker.request)
            del req["map"]
            parent = worker.send(dict(req, output=str(Path(ephemeral) / "image")))
            assert parent["ok"] and parent["parent"] is None
        restarted = worker.pair(work, [name], ordered=True, mapped=False)
        assert restarted["parent"] == parent["key"] and not restarted["reusedTokens"]

    # The only raw label pointer the worker can receive must point to
    # a complete bounded NUL-terminated path. Exercise malformed frames
    # directly, independently of the launcher's path and size checks.
    engine = Path(str(builds.tool) + ".worker")
    command = [*builds.runner, engine, "/dev/null", "/dev/null", "/dev/null",
               *flags, "-o", "bad", "--target", builds.target]
    for count, labels in ((0, b""), (1, b"x"), (1, b"\0"), (2, b"ok\0"),
                          (1, b"x\0y\0"), (1, b"x" * 4096 + b"\0"), (2049, b"x\0")):
        data = struct.pack("<QQQ", 4, count, len(labels)) + labels + struct.pack("<Q", len(BASE)) + BASE
        execute(command, work, 2, data)
        assert not (work / "bad").exists()

    # Exceptionally long label sets use the old argv path. Stay well
    # below Linux's usual 2 MiB argv limit, even under QEMU.
    prefix = ("x" * 200 + "/") * 9
    paths = [prefix + f"m{i}.oil" for i in range(280)]
    (work / prefix).mkdir(parents=True)
    for i, path in enumerate(paths):
        (work / path).write_bytes(BASE if not i else b"// empty\n")
    assert sum(len(path) + 1 for path in paths) > 500000
    with Worker(builds, flags) as worker:
        first = worker.pair(work, paths, ordered=True)
        assert worker.pair(work, paths, ordered=True)["parent"] == first["key"]
        assert worker.pair(work, [name], ordered=True)["parent"] is None


def graph(builds, work, flags):
    """Real 4,080-function reduction tree plus constants, records and imports."""
    inputs, index, expected = projects.project("protocol", "base")
    paths = [m["path"] for m in index["modules"]]
    for name, data in inputs.items():
        (work / name).write_bytes(data)
    cache = work / "cache"
    assert builds.pair(work, paths, cache, flags, expected=expected.encode())["reused"] == 0
    warm = builds.pair(work, paths, cache, flags)
    assert warm["reused"] >= 4080
    leaf = work / "part0.oil"
    changed = leaf.read_bytes().replace(b"checksum(4065)", b"checksum(4066)")
    assert changed != leaf.read_bytes()
    leaf.write_bytes(changed)
    edit = builds.pair(work, paths, cache, flags)
    # The changed leaf and its seven ancestors are the only dirty tree nodes.
    assert edit["reused"] == warm["reused"] - 8, (warm, edit)
    assert edit["output"] != warm["output"]
    for edit in ("bad-private", "bad-signature", "bad-constant", "bad-test", "constant", "test"):
        inputs, _, expected = projects.project("protocol", edit)
        for name, data in inputs.items():
            (work / name).write_bytes(data)
        report = builds.pair(work, paths, cache, flags, reject=edit.startswith("bad"),
                             expected=expected.encode())
        if edit == "constant":
            assert report["reused"] == 0


def tests(builds, folder, paths, cache, flags, fail):
    # Use oproject's own full-suite planner. Its generated main preserves
    # the original module name, imports, trailing tests and private scopes.
    suite = builds.tmp / "suite"
    path = execute([suite, "prepare", *paths], folder).stdout.strip().decode()
    (folder / ".suite.oil").replace(folder / path)
    result = builds.pair(folder, paths, cache, flags)
    (folder / ".results").write_bytes(result["output"])
    report = execute([suite, "results", *paths], folder, int(fail),
                     data=(folder / ".rows").read_bytes())
    rows = json.loads(report.stdout)
    assert rows["ok"] != fail and rows["failed"] == int(fail)
    assert rows["passed"] == 2 - int(fail)
    return result


def corpus(builds, work, flags, fixtures, name):
    app, suite = work / "app", work / "suite"
    images = [cache / "obuild.v1" for cache in (app, suite)]
    edits = list(fixtures.EDITS)
    edits.remove("rollback")
    edits.insert(edits.index("failed") + 1, "rollback")
    for edit in edits:
        folder = work / edit
        paths = fixtures.materialize(name, edit, folder)
        if edit != "base" and edit != "rollback":
            for image, data in zip(images, base):
                image.write_bytes(data)
        reject = edit in ("failed", "bad-effect", "bad-layout")
        program = builds.pair(folder, paths, app, flags, packed=True, reject=reject)
        if reject:
            continue
        assert program["cache"]["published"]
        runner = tests(builds, folder, paths, suite, flags, edit == "bad-test")
        if edit == "base":
            base = [image.read_bytes() for image in images]
            assert program["reused"] == runner["reused"] == 0
        if edit == "rollback":
            assert program["reused"] == program["eligible"]
            assert runner["reused"] == runner["eligible"]
        if name == "large" and edit in ("location", "test-rename", "effect", "bad-test"):
            assert program["reused"] >= 4080 and runner["reused"] >= 4080, edit


class Worker:
    def __init__(self, builds, flags, target=None, launch=None):
        self.builds = builds
        self.tmp = builds.tmp
        self.flags = flags
        self.target = target or builds.target
        self.engine = Path(str(builds.tool) + ".worker")
        self.proc = subprocess.Popen(
            [*(launch or [builds.tool]), "serve", *flags, "--target", self.target, "--opack", builds.tmp / "opack"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env={**os.environ, "OBUILD_RUNNER": "".join(builds.runner)})
        self.compiler = hashlib.sha256(self.engine.read_bytes()).hexdigest()
        assert json.loads(self.proc.stdout.readline()) == dict(
            schema="oil.obuild.ready.v1", compiler=self.compiler, flags=list(flags), target=self.target)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.proc.stdin.close()
        self.proc.stdout.close()
        assert self.proc.wait(timeout=30) == 0

    def send(self, request):
        self.proc.stdin.write(json.dumps(request).encode() + b"\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def pair(self, project, paths, cache=None, flags=None, *, reject=False, mapped=True,
             packed=False, cold=False, ordered=False, locked=False):
        """Exercise the public line protocol, including generated suite sources."""
        self.builds.total += 1
        dest = Path(tempfile.mkdtemp(dir=self.builds.tmp))
        if packed:
            data = execute([self.builds.tmp / "opack", "snapshot-locked", ".", "--manifest-digest"],
                           project).stdout
        else:
            manifest = read(project / "Oil.pack") or b""
            data = hashlib.sha256(manifest).hexdigest().encode() + b"  Oil.pack\n"
            data += b"".join(p.encode() + b"\0" + (project / p).read_bytes() + b"\0"
                             for p in paths) + b"\0"
        snapshot = dest / "input"
        snapshot.write_bytes(data)
        image, rebuilt = dest / "clean", dest / "rebuilt"
        source_map, replay_map = dest / "clean.map", dest / "rebuilt.map"
        command = [*self.builds.runner, self.builds.clean, "build", *self.flags]
        request = dict(snapshot=str(snapshot), sha256=hashlib.sha256(data).hexdigest(),
                       output=str(rebuilt), cold=cold)
        if ordered:
            request = dict(root=str(project), sources=[[p, hashlib.sha256((project / p).read_bytes()).hexdigest()]
                                                        for p in paths], output=str(rebuilt), cold=cold)
        if locked:
            request = dict(project=str(project), lockSha256=hashlib.sha256((project / "Oil.lock").read_bytes()).hexdigest(),
                           output=str(rebuilt), cold=cold)
        if mapped:
            command.extend(["--map", source_map])
            request["map"] = str(replay_map)
        command.extend([*paths, "-o", image, "--target", self.target])
        oracle = execute(command, project, 2 if reject else 0)
        result = self.send(request)
        assert result["schema"] == "oil.obuild.session.v1" and result["compiler"] == self.compiler
        assert result["flags"] == list(self.flags) and result["target"] == self.target
        assert result["status"] == oracle.returncode and result["ok"] != reject, result
        assert result["stderr"].encode("utf-8", "surrogateescape") == oracle.stderr
        if reject:
            assert oracle.stderr and not any(p.exists() for p in (image, rebuilt, source_map, replay_map))
        else:
            assert result["count"] >= result["eligible"] >= result["reused"] >= 0
            assert bool(result["reused"]) == bool(result["reusedBytes"])
            assert image.read_bytes() == rebuilt.read_bytes()
            assert read(source_map) == read(replay_map) and replay_map.exists() == mapped
            if self.target == self.builds.target:
                clean = execute([*self.builds.runner, image], dest)
                replay = execute([*self.builds.runner, rebuilt], dest)
                assert (clean.stdout, clean.stderr) == (replay.stdout, replay.stderr)
                result["output"] = replay.stdout
        self.request = request
        return result


TYPED = b"""const BOOST: u64 = 1;
record Ticket(id: u64, cost: u64);
record Wrap<T>(value: T);
fn issue(x:u64)->Ticket { Ticket(id:x, cost:wrap_add(x,BOOST)) }
fn project(x:Ticket)->u64 { x.cost }
fn accept(x:Ticket)->result<Ticket,u64> { ok(x) }
fn reject(x:u64)->result<u64,Ticket> { err(Ticket(id:x,cost:1)) }
fn generic(x:u64)->result<Wrap<u64>,Wrap<bool>> { ok(Wrap(value:x)) }
fn main()->unit needs{stdout} {
    let a = match accept(issue(41)) { ok(t){project(t)} err(e){e} };
    let b = match reject(12) { ok(n){n} err(t){t.id} };
    let c = match generic(7) { ok(w){w.value} err(e){0} };
    print(a); print(b); print(c)
}
"""


def checked_controls(builds, work):
    cache = work / "cache"
    checked = ("--checked",)
    paths = ["app.oil"]
    source = work / paths[0]
    uncertain = b"""fn leaf()->u64{1}
fn main()->unit needs{native,stdout}{
    borrow v=packed_slice(14,1);
    let ignored=packed_set(cell(99),35);
    print(slice_len(v))
}
"""
    source.write_bytes(uncertain)
    builds.pair(work, paths, cache, BOTH, expected=b"1\n")
    builds.pair(work, paths, cache, checked, reject=True)
    with Worker(builds, BOTH) as worker:
        assert worker.pair(work, paths)["output"] == b"1\n"
    with Worker(builds, checked) as worker:
        error = worker.pair(work, paths, reject=True)
        assert "cannot prove write disjoint" in error["stderr"]
        source.write_bytes(uncertain.replace(b"cell(99)", b"15"))
        assert not builds.pair(work, paths, cache, checked)["reused"]
        parent = worker.pair(work, paths)
        assert worker.pair(work, paths)["reused"] == 1
        source.write_bytes(uncertain)
        assert worker.pair(work, paths, reject=True)["parent"] == parent["key"]
        source.write_bytes(b"fn main()->unit{let lost=ok(1);}")
        worker.pair(work, paths, reject=True)
    source.write_bytes(TYPED)
    legacy = builds.pair(work, paths, cache, BOTH)
    first = builds.pair(work, paths, cache, checked)
    assert first["cache"]["key"] != legacy["cache"]["key"] and not first["reused"]
    assert builds.pair(work, paths, cache, checked)["reused"] == 5
    assert not builds.pair(work, paths, cache, BOTH)["reused"]
    with Worker(builds, checked) as worker:
        parent = worker.pair(work, paths)
        assert worker.pair(work, paths)["reusedTyped"] == 5
    with Worker(builds, BOTH) as worker:
        assert worker.pair(work, paths)["key"] != parent["key"]


def typed_controls(builds, work, flags):
    """Same constructor bytes must not mask a layout, constant or summary change."""
    source = work / "app.oil"
    cache = work / "cache"
    expected = b"42\n12\n7\n"
    with Worker(builds, flags) as worker:
        def check(text, reject=False, mapped=True):
            source.write_bytes(text)
            offline = builds.pair(work, ["app.oil"], cache, flags, reject=reject, mapped=mapped)
            live = worker.pair(work, ["app.oil"], reject=reject, mapped=mapped)
            if not reject:
                assert live["output"] == offline["output"]
                return offline, live

        first, parent = check(TYPED)
        assert first["eligible"] == parent["eligible"] == 5
        assert not first["reused"] and not parent["reusedTokens"]
        warm, live = check(TYPED)
        assert warm["reused"] == live["reusedTyped"] == 5 and live["reusedTokens"]
        assert live["output"] == expected
        shifted = TYPED.replace(b"fn issue", b"// a longer comment\nfn issue")
        warm, live = check(shifted)
        assert warm["reused"] == live["reusedTyped"] == 5
        constant = shifted.replace(b"= 1;", b"= 2;")
        warm, live = check(constant)
        assert warm["reused"] == live["reusedTyped"] == 0
        assert live["output"] == b"43\n12\n7\n"
        reordered = TYPED.replace(b"id: u64, cost: u64", b"cost: u64, id: u64")
        warm, live = check(reordered)
        assert warm["reused"] == live["reusedTyped"] == 0
        assert live["output"] == expected
        for bad in (TYPED.replace(b"cost: u64", b"fee: u64"),
                    TYPED.replace(b"value: T", b"value: bool"),
                    TYPED.replace(b"err(Ticket", b"ok(Ticket"),
                    TYPED.replace(b"ok(x)", b"err(x)"),
                    TYPED.replace(b"x.cost", b"x.price"),
                    TYPED.replace(b"fn project", b"fn worker_archive")):
            check(bad, reject=True)
        check(TYPED, mapped=False)
        warm, live = check(TYPED, mapped=False)
        assert warm["reused"] == live["reusedTyped"] == 5
        # The worker-only primitives must never reach user programs.
        for expression in (b'worker_archive("archive")', b"clear_worker()", b"let path = worker_path(1220000);"):
            check(b"fn main()->unit needs{native,fs}{" + expression + b"}", reject=True)


def locked_session(builds, work, flags):
    """The actual lock, directories and import list matter even on a warm lookup."""
    (work / "src").mkdir()
    helper = work / "src/helper.oil"
    entry = work / "src/main.oil"
    other = work / "src/other.oil"
    helper.write_bytes(b"fn value()->u64 { 40 }")
    other.write_bytes(b"/// A documented function.\nfn extra()->u64 { 2 }")
    entry.write_bytes(b"use helper; fn main()->unit needs{stdout}{ print(wrap_add(value(),extra())) }")
    manifest = work / "Oil.pack"
    manifest.write_bytes(b"root test\npackage test\n  source src/helper.oil\n"
                         b"  source src/other.oil\n  source src/main.oil\n")
    lock = work / "Oil.lock"
    paths = ["src/helper.oil", "src/other.oil", "src/main.oil"]

    def lock_project():
        lock.write_bytes(execute([builds.tmp / "opack", "lock", "."], work).stdout)

    with Worker(builds, flags) as worker:
        def run(**options):
            return worker.pair(work, paths, locked=True, **options)

        lock_project()
        assert not run()["reusedOrder"]
        warm = run()
        assert warm["reusedOrder"] and warm["reusedTokens"] and warm["reused"] == 2
        assert warm["output"] == b"42\n"
        request = dict(worker.request, output=str(work / "x"), map=str(work / "y"))
        # Equal output names can alias through different parent paths.
        (work / "alias").symlink_to(".")
        clash = worker.send(dict(request, map=str(work / "alias/x")))
        assert not clash["ok"] and "distinct image and map paths" in clash["stderr"]
        assert not (work / "x").exists()
        assert "SHA-256" in worker.send(dict(request, lockSha256="0" * 64))["stderr"]
        assert not worker.send(dict(request, sources=[]))["ok"]
        helper.write_bytes(b"fn value()->u64 { 400 }")
        assert "Oil.lock mismatch" in worker.send(request)["stderr"]
        lock_project()
        first = run()
        assert first["reusedOrder"] and first["reusedTokens"] and first["output"] == b"402\n"
        # A rejected compilation releases the descriptor slots. Restarting
        # may use the sealed parent, but never the old resident tables.
        descriptors = Path(f"/proc/{worker.proc.pid}/fd")
        steady = len(list(descriptors.iterdir()))
        helper.write_bytes(b"fn value()->u64 { false }")
        lock_project()
        assert run(reject=True)["parent"] == first["key"]
        helper.write_bytes(b"fn value()->u64 { 401 }")
        lock_project()
        recovered = run()
        assert recovered["parent"] == first["key"] and recovered["reusedTokens"] == 0
        assert recovered["output"] == b"403\n" and run()["reusedTokens"]
        assert len(list(descriptors.iterdir())) == steady
        entry.write_bytes(entry.read_bytes().replace(b"use helper;", b"use other;"))
        lock_project()
        assert not run()["reusedOrder"]
        current = run()
        assert current["reusedOrder"] and current["reusedTokens"]
        request = dict(worker.request, output=str(work / "x"), map=str(work / "y"))
        (work / "src").rename(work / "moved")
        (work / "src").symlink_to("moved")
        assert not worker.send(request)["ok"]
        (work / "src").unlink()
        (work / "moved").rename(work / "src")
        lock.write_bytes(lock.read_bytes() + b"\n")
        assert not worker.send(dict(request, lockSha256=hashlib.sha256(lock.read_bytes()).hexdigest()))["ok"]
        assert not (work / "x").exists() and not (work / "y").exists()
        lock_project()
        assert run()["parent"] == current["key"]
        manifest.write_bytes(b"# changed\n" + manifest.read_bytes())
        lock_project()
        changed = run()
        assert not changed["reusedOrder"] and changed["parent"] is None
        assert not run(cold=True)["reusedOrder"]


def session_controls(builds, work, flags):
    main = work / "main.oil"
    code = (b"fn adjust(x:u64)->u64{wrap_add(x,1)}\n"
            b"fn pair()->u64{wrap_add(adjust(4),adjust(5))}\n"
            b"fn main()->unit needs{stdout}{print(pair())}")
    wider = code.replace(b"wrap_add(x,1)", b"wrap_add(wrap_add(x,4),1)")
    with Worker(builds, flags) as worker:
        def run(data=code, **options):
            main.write_bytes(data)
            return worker.pair(work, ["main.oil"], **options)

        base = run()
        assert base["reused"] == 0 and base["output"] == b"11\n"
        changed = run(wider)
        assert changed["parent"] == base["key"] and changed["key"] != base["key"]
        assert changed["reused"] == 1 and changed["output"] == b"19\n"
        # Input, destination, frame and digest failures cannot evict the parent.
        saved = worker.request
        assert not worker.send(saved)["ok"]
        snapshot = Path(saved["snapshot"])
        data = snapshot.read_bytes()
        request = dict(saved, output=str(work / "x"), map=str(work / "y"))
        snapshot.write_bytes(data.replace(b"x,4", b"x,3"))
        assert "SHA-256 mismatch" in worker.send(request)["stderr"]
        for bad in (data[:-1], data.replace(b"main.oil", b"../evil.oil"),
                    data[:-1] + b"main.oil\0x\0\0", data[:-1] + b"main.oil/x.oil\0x\0\0"):
            snapshot.write_bytes(bad)
            assert not worker.send(dict(request, sha256=hashlib.sha256(bad).hexdigest()))["ok"]
        assert not worker.send({})["ok"] and not worker.send(dict(request, stale=True))["ok"]
        assert not (work / "x").exists() and not (work / "y").exists()
        for bad in (code.replace(b"x:u64", b"x:u64[0..=4]"),
                    code.replace(b"u64{wrap_add(x,1)}", b"bool{true}"),
                    code.replace(b"u64{wrap_add(x,1)}", b"u64 needs{stdout}{print(x);x}"),
                    code.replace(b"adjust(x:u64)", b"adjust(x:u64,y:u64)"),
                    code.replace(b"adjust(x:u64)", b"other(x:u64)"),
                    code.replace(b"adjust(4)", b"adjust(true)"),
                    code.replace(b"fn pair()", b"//fn pair()"), b"use missing;\n" + code):
            assert run(bad, reject=True)["parent"] == changed["key"]
        restored = run()
        assert restored["parent"] == changed["key"] and restored["reused"] == 1
        assert restored["key"] == base["key"]
        assert run(cold=True)["reused"] == 0
        assert run(mapped=False)["parent"] is None and run(wider, mapped=False)["reused"] == 1
        parent = run()
        assert parent["parent"] is None
        # Stay inside the packed input budget but emit across the resident
        # builtin spans and token scratch. The sealed parent must survive,
        # and the next request must rebuild the overwritten tables.
        huge = run(code + b"\nfn big(x:u64[1..=10])->u64{" + b"x%" * 150000 + b"x}")
        assert huge["parent"] == parent["key"] and not huge["published"]
        assert huge["imageBytes"] > 2900000
        recovered = run()
        assert recovered["parent"] == parent["key"] and recovered["reusedTokens"] == 0
        assert recovered["reused"] == 1 and run()["reusedTokens"]
        assert not run(code + b" " * 524288)["published"]
        assert run()["reused"] == 1
        (work / "Oil.pack").write_bytes(b"# new manifest")
        assert run()["parent"] is None
        # Keep both file names and the caller's bytes. Moving a private helper
        # across the boundary must not resolve through the old relocation.
        other = work / "other.oil"
        helper, body = code.split(b"\n", 1)
        other.write_bytes(b"")
        main.write_bytes(b"private " + code)
        paths = ["other.oil", "main.oil"]
        assert worker.pair(work, paths)["parent"] is None
        assert worker.pair(work, paths)["reused"] == 1
        other.write_bytes(b"private " + helper)
        main.write_bytes(body)
        worker.pair(work, paths, reject=True)
        main.write_bytes(b"private " + code)
        assert worker.pair(work, paths[::-1])["parent"] is None
        assert run(ordered=True)["parent"] is None
        direct = dict(worker.request, output=str(work / "x"), map=str(work / "y"))
        main.write_bytes(wider)
        assert "SHA-256 mismatch" in worker.send(direct)["stderr"]
        assert not worker.send(dict(direct, snapshot=str(snapshot)))["ok"]
        assert not worker.send(dict(direct, sources=direct["sources"] * 2))["ok"]
        assert not worker.send(dict(direct, sources=[["../main.oil", ""]]))["ok"]
        assert not (work / "x").exists() and not (work / "y").exists()
        assert run(wider, ordered=True)["reused"] == 1
        run(code + b"\0", ordered=True, reject=True)
        assert run(ordered=True)["reused"] == 1
        assert run()["parent"] is None
        # A forward reference goes through ordering before a row can commit.
        forward = body.split(b"\n")[0] + b"\n" + helper + b"\n" + body.split(b"\n")[1]
        run(forward)
        assert run(forward)["reused"] == 1
        if flags:
            run(b"fn main()->unit{let lost=ok(1);}", reject=True)
            run((ROOT / "bootstrap/tests/strict-spans/overlap.oil").read_bytes(), reject=True)
    target = "linux-arm64" if builds.target == "linux-x64" else "linux-x64"
    with Worker(builds, flags, target) as worker:
        assert run()["reused"] == 0 and run(wider)["reused"] == 1


def session_corpus(builds, work, flags, fixtures, name):
    # Independent application and test sessions. Reseed the actual parent
    # on every transition, including a failed request before rollback.
    with Worker(builds, flags) as app, Worker(builds, flags) as suite:
        base = work / "base"
        original = fixtures.materialize(name, "base", base)
        for edit in fixtures.EDITS[1:]:
            parent = app.pair(base, original, cold=True, packed=True)
            assert parent["reused"] == 0 and parent["parent"] is None
            if edit == "rollback":
                app.pair(work / "failed", original, packed=True, reject=True)
            project = work / edit
            paths = fixtures.materialize(name, edit, project)
            reject = edit in ("failed", "bad-effect", "bad-layout")
            result = app.pair(project, paths, packed=True, reject=reject)
            if edit in ("dependency", "delete"):
                assert result["parent"] is None and result["reused"] == 0
            else:
                assert result["parent"] == parent["key"]
            if not reject:
                runner = tests(suite, project, paths, None, flags, edit == "bad-test")
                if name == "large" and edit not in ("delete", "dependency"):
                    assert result["reused"] >= 4080, edit
                if edit == "rollback":
                    assert result["key"] == parent["key"]
                assert runner["published"]


def main():
    tmp, target, *runner = sys.argv[1:]
    builds = Builds(Path(tmp), target, runner)
    fixture_path = Path(os.environ.get("OBUILD_FIXTURES", ROOT / "bench/agent/edit-oracle/fixtures.py"))
    if fixture_path.is_file() or "OBUILD_FIXTURES" in os.environ:
        spec = util.spec_from_file_location("fixtures", fixture_path)
        fixtures = util.module_from_spec(spec)
        spec.loader.exec_module(fixtures)
    else:
        print("BUILD-1 fixtures unavailable, skipping optional frozen edit cases.")
        fixtures = None
    with tempfile.TemporaryDirectory(dir=tmp) as directory:
        def fresh():
            return Path(tempfile.mkdtemp(dir=directory))
        launcher(builds, fresh())
        publication(builds, fresh())
        failed_publication(builds, fresh())
        frames(builds, fresh())
        development_examples(builds, fresh())
        checked_controls(builds, fresh())
        for flags in ((), BOTH, ("--checked",)):
            controls(builds, fresh(), flags)
            session_controls(builds, fresh(), flags)
            typed_controls(builds, fresh(), flags)
            locked_session(builds, fresh(), flags)
            graph(builds, fresh(), flags)
            if fixtures:
                for name in fixtures.PROJECTS:
                    corpus(builds, fresh(), flags, fixtures, name)
                    session_corpus(builds, fresh(), flags, fixtures, name)
            print(target, list(flags), "passed", flush=True)
        print(target, builds.total, "clean vs incremental builds passed")


if __name__ == "__main__":
    main()
