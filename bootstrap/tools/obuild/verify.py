"""Compare emitted images, maps, failures and real project runners to fresh builds."""
import hashlib
from importlib import import_module, util
import json
import os
from pathlib import Path
import signal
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
        publication(builds, fresh())
        for flags in ((), BOTH):
            controls(builds, fresh(), flags)
            graph(builds, fresh(), flags)
            if fixtures:
                for name in fixtures.PROJECTS:
                    corpus(builds, fresh(), flags, fixtures, name)
            print(target, list(flags), "passed", flush=True)
        print(target, builds.total, "clean vs incremental builds passed")


if __name__ == "__main__":
    main()
