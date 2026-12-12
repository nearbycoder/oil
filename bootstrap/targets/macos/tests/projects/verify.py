"""Stage locked project workflows on Linux and replay them on Apple silicon."""

from hashlib import sha256
import json
from pathlib import Path
import platform
import runpy
import shutil
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
MAC = "macos-arm64"
# Pin dependency order separately from both opack and the source manifests.
PROJECTS = {
    "project": (["vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"], "order", 3),
    "inventory": (["src/locker.oil", "src/main.oil"], "reserve", 5),
    "events": (["src/mixer.oil", "src/main.oil"], "on_click", 4),
    "frames": (["src/protocol.oil", "src/main.oil"], "validate", 3),
    "tiles": (["src/left.oil", "src/right.oil", "src/main.oil"], "visible_tiles", 4),
}


def modules(directory, names):
    return [f"{directory}/{name}.oil" for name in names.split()]


INDEX = modules("tools/oindex", "scan declarations links query buffer json")
JSON = modules("lib/json", "strings parse navigation")
SHA = "targets/macos/sha256.oil"
HELPERS = {
    "opack": ["lib/ascii.oil", SHA] + modules("tools/opack", "manifest order imports main"),
    "suite": modules("tools/oindex", "scan declarations buffer") + JSON
             + ["lib/json/values.oil"] + modules("tools/oproject", "baseline suite"),
    "osession": INDEX + modules("lib/utf8", "codec packed") + JSON + [SHA]
                + modules("tools/osession", "snapshot request context main"),
}
for helper in ("context", "rewrite", "label"):
    HELPERS[helper] = INDEX + ["tools/olint/builtins.oil", "tools/oindex/rename.oil",
                               f"tools/oagent/{helper}.oil"]
DRIVERS = ["tools/opack/build.sh", "tools/oproject/oproject", "tools/oproject/cache.sh",
           "tools/oagent/oagent", "tools/osession/build.sh"]
IMAGES = len(HELPERS) + len(PROJECTS) + 1  # Include the cached focused runner.


def run(cwd, *args, data=b"", status=0, stderr=b""):
    # Use the system Bash and utilities even if another toolchain is on PATH.
    result = subprocess.run(args, cwd=cwd, input=data, capture_output=True, timeout=60,
                            env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C",
                                 "TMPDIR": tempfile.gettempdir()})
    if result.returncode != status or result.stderr != stderr:
        raise RuntimeError(f"{cwd}: {args} expected exit {status}, stderr {stderr!r}, "
                           f"got {result.returncode}, {result.stderr[:500]!r}, {result.stdout[:500]!r}")
    return result.stdout


def signed(image):
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", image], check=True, timeout=30)


def digest(data):
    return sha256(data).hexdigest()


def snapshot(app, paths):
    # osession hashes only these pairs. oagent also covers the manifest,
    # snapshot terminator, compiler and every helper it built for this query.
    return b"".join(p.encode() + b"\0" + (app / p).read_bytes() + b"\0" for p in paths)


def agent_snapshot(seed, work, app, paths):
    locked = (app / "Oil.lock").read_bytes().splitlines(keepends=True)[0]
    payload = locked + snapshot(app, paths) + b"\0"
    hashes = f"{digest(seed.read_bytes())}  seed\n"
    for name in ("opack", "context", "rewrite", "label"):
        hashes += f"{digest((work / name).read_bytes())}  {name}\n"
    return digest((hashes + f"{digest(payload)}  input\n").encode())


def stage(bundle, linux, cross):
    host = {("Linux", "x86_64"): "linux-x64", ("Linux", "aarch64"): "linux-arm64"}.get(
        (platform.system(), platform.machine()))
    if not host:
        sys.exit("Stage on Linux x64 or ARM64")
    bundle.mkdir()
    shutil.copyfile(__file__, bundle / "verify.py")
    src = bundle / "src"
    root = HERE.parents[3]
    files = set(DRIVERS).union(*HELPERS.values())
    for name, (paths, _, _) in PROJECTS.items():
        files.update(f"examples/{name}/{p}" for p in ["Oil.pack", "Oil.lock", *paths])
    files.update(["examples/events/verify.py", "examples/frames/verify.py"])
    for path in sorted(files):
        (src / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / path, src / path)

    images = bundle / "cross"
    images.mkdir()
    for name, sources in HELPERS.items():
        run(src, cross, "build", *sources, "-o", images / name)
    checks = {}
    for name, (paths, _, _) in PROJECTS.items():
        app = src / "examples" / name
        checks[name] = json.loads(run(app, cross, "check", "--json", *paths))
        run(app, cross, "build", *paths, "-o", images / name)

    # Generate the standalone runner independently of oproject's cache.
    with tempfile.TemporaryDirectory() as tmp:
        suite = Path(tmp) / "suite"
        run(src, linux, "build", *HELPERS["suite"], "-o", suite)
        app = Path(tmp) / "app"
        shutil.copytree(src / "examples/project", app)
        run(app, suite, "focus", "--only", "test_remaining", *PROJECTS["project"][0])
        focused = (app / ".focused.oil").read_bytes()
        assert b"fn test_remaining" in focused and b"fn order(" in focused
        assert b"test_exact_stock" not in focused and b"test_shortfall" not in focused
        run(app, cross, "build", ".focused.oil", "-o", images / "focused")

    verify_image = runpy.run_path(str(HERE.parents[1] / "verify.py"))["verify_image"]
    for image in images.iterdir():
        verify_image(image.read_bytes())
    reports = exercise(bundle, linux, host, checks)
    (bundle / "manifest.json").write_text(json.dumps({"checks": checks, "linux": reports}))
    print(f"Staged {IMAGES} verified Mach-O images and Linux results in {bundle}")


class Workflow:
    def __init__(self, bundle, compiler, host, work):
        self.work = work
        self.host = host
        self.root = work / "bootstrap"
        shutil.copytree(bundle / "src", self.root)
        self.project = self.root / "tools/oproject/oproject"
        self.agent = self.root / "tools/oagent/oagent"
        self.seed = self.root / "seeds" / f"oil-{host}"
        self.seed.parent.mkdir()
        shutil.copy(compiler, self.seed)
        self.images = bundle / "cross"
        if host == MAC:
            signed(self.seed)
        for name, sources in HELPERS.items():
            image = work / name
            if name in ("opack", "osession"):
                run(self.root, self.root / f"tools/{name}/build.sh", image, host)
            else:
                run(self.root, self.seed, "build", *sources, "-o", image)
            self.verify_image(image)

    def verify_image(self, image):
        if self.host == MAC:
            signed(image)
            if image.read_bytes() != (self.images / image.name).read_bytes():
                raise RuntimeError(f"{image.name}: native and cross-built Mach-O differ")

    def project_report(self, app, command, *args, status=0, stage=None):
        raw = run(app, self.project, command, ".", *args, status=status)
        report = json.loads(raw)
        assert report["schema"] == "oil.project.v1" and report["command"] == command, report
        assert report["target"] == self.host and report["locked"] is True, report
        assert report["ok"] is (status == 0) and report["stage"] == (stage or command), report
        return report

    def agent_report(self, app, command, *args, stage="context", status=0, stderr=b""):
        raw = run(app, self.agent, command, ".", *args, status=status, stderr=stderr)
        report = json.loads(raw)
        assert report["schema"] == "oil.agent.v1" and report["stage"] == stage, report
        assert report["ok"] is (status == 0), report
        if status == 0:
            assert report["target"] == self.host, report
        return report

    def application(self, name, paths, count, expected_check):
        app = self.root / "examples" / name
        assert run(app, self.project, "lock") == (app / "Oil.lock").read_bytes(), name
        direct = json.loads(run(app, self.seed, "check", "--json", *paths))
        assert direct["schema"] == "oil.check.v1" and direct["ok"], direct
        if self.host != MAC:
            # Linux has a different builtin table and executable format.
            expected_check = dict(expected_check, tokenSlots=direct["tokenSlots"],
                                  imageBytes=direct["imageBytes"])
        assert direct == expected_check, (name, direct, expected_check)
        check = self.project_report(app, "check", "--locked", "--json")
        assert check["checkTarget"] == self.host and check["check"] == direct, check
        full = self.project_report(app, "test", "--timeout", "10")
        suite = full["suite"]
        assert suite["schema"] == "oil.test.v1" and suite["ok"] and "partial" not in suite, full
        assert len(suite["tests"]) == suite["passed"] == count and suite["failed"] == 0, full
        for row in suite["tests"]:
            source = (app / row["file"]).read_bytes()
            assert row["ok"] and source[row["byte"]:].startswith(row["name"].encode()), row

        image = self.work / name
        build = self.project_report(app, "build", "--target", self.host, "-o", image)
        self.verify_image(image)
        artifact = {"sha256": digest(image.read_bytes()), "bytes": image.stat().st_size}
        assert build["check"] == direct and build["artifact"] == artifact, build
        assert build["checkTarget"] == self.host and direct["imageBytes"] == artifact["bytes"], build
        if name == "project":
            assert run(app, image) == b"Remaining stock: 12\n"
        elif name == "tiles":
            assert run(app, image) == b"3\n"
            focused = self.project_report(app, "test", "--only", "test_clipped",
                                          "--strict-borrows", "--must-use", "--timeout", "10")
            assert focused["suite"]["tests"] == [row for row in suite["tests"]
                                                  if row["name"] == "test_clipped"], focused
        elif name == "inventory":
            assert run(app, image) == (b"SKU 4012 locker 17 available 12 held 0\n"
                                       b"SKU 4012 locker 17 available 5 held 7\n"
                                       b"SKU 4012 locker 17 available 5 held 0\n")
        else:
            # Run the examples' own independent byte oracles on the published inode.
            tests = runpy.run_path(str(app / "verify.py"))
            tests["verify" if name == "events" else "check"]([image])
        return full

    def queries(self, app, paths, symbol, suite):
        expected = agent_snapshot(self.seed, self.work, app, paths)
        impact = self.agent_report(app, "context", symbol)
        deps = self.agent_report(app, "context", "main", "--deps")
        assert impact["snapshot"] == deps["snapshot"] == expected, (app, impact, deps)
        contexts = [impact["context"], deps["context"]]
        tests = [r["name"] for r in suite["tests"]]
        # Only the wrong-ticket case uses collect without first calling reserve.
        impacted = [name for name in tests if name != "test_wrong_ticket"]
        assert contexts[0]["root"] == symbol and contexts[0]["tests"] == impacted, contexts[0]
        assert contexts[1]["root"] == "main" and contexts[1]["tests"] == [], contexts[1]
        requests = [{"mode": "impact", "name": symbol}, {"mode": "deps", "name": "main"}]
        if app.name == "project":
            call = self.agent_report(app, "context-position", "2", "4", "24")
            assert call["snapshot"] == expected and call["context"]["tests"] == tests, call
            assert call["context"]["cursor"]["name"] == "order", call
            contexts.append(call["context"])
            requests.append({"mode": "impact", "file": 2, "line": 4, "column": 24})

        # Interleave errors with guarded requests in a single process. Leave
        # the final request unterminated so EOF must flush the last reply.
        token = digest(snapshot(app, paths))
        lines = [b'{"mode":"snapshot"}', b'{', b'{"mode":"tests"}',
                 b'{"mode":"effect","name":"stdout"}',
                 json.dumps({"mode": "tests", "snapshot": "0" * 64}).encode()]
        lines.extend(json.dumps(dict(q, snapshot=token)).encode() for q in requests)
        raw = run(app, self.work / "osession", *paths, data=b"\n".join(lines))
        replies = [json.loads(line) for line in raw.splitlines()]
        assert len(lines) == len(replies) and raw.endswith(b"\n"), (app, raw)
        for reply in replies:
            assert reply["schema"] == "oil.session.v1" and reply["snapshot"] == token, reply
        info, malformed, selected, effect, stale = replies[:5]
        assert info["ok"] and info["files"] == paths and info["mode"] == "snapshot", info
        assert not malformed["ok"] and malformed["error"]["code"] == "invalid_json", malformed
        assert selected["ok"] and selected["tests"] == tests, selected
        assert effect["ok"] and effect["effect"] == "stdout", effect
        assert "main" in [r["name"] for r in effect["declarations"]], effect
        assert all("stdout" in r["effects"] for r in effect["declarations"]), effect
        assert not stale["ok"] and stale["error"]["code"] == "stale_snapshot", stale
        for context, reply in zip(contexts, replies[5:]):
            assert reply["ok"], reply
            del reply["snapshot"]
            assert context == dict(reply, schema="oil.context.v1", files=paths), (context, reply)
        return raw.decode(), expected

    def edit(self, app, full, token):
        patch = self.work / "labels.patch"
        result = self.agent_report(app, "label", "Receipt", "--snapshot", token, "-o", patch,
                                   stage="publish")
        assert result["snapshot"] == token and result["before"] == full, result
        assert result["imageSha256"] == digest((self.work / "project").read_bytes()), result
        assert result["patchSha256"] == digest(patch.read_bytes()), result
        after = result["after"]
        assert after["ok"] and after["locked"] and after["suite"]["passed"] == 3, after
        assert after["baseline"] == {"ok": True, "required": 3, "discovered": 3,
                                     "missing": [], "added": []}, after
        diff = patch.read_bytes()
        assert b"+++ b/Oil.lock\n" in diff and b"+++ b/src/receipt.oil\n" in diff, diff
        assert b"Receipt(filled: true, quantity: left)" in diff, diff
        assert b"Receipt(filled: false, quantity: missing)" in diff, diff
        return diff.decode()

    def focus(self, app, full, token):
        cache = self.work / "cache"
        args = ("test", "--only", "test_remaining", "--cache-dir", cache, "--timeout", "10")
        source = app / "src/main.oil"
        original = source.read_bytes()
        baseline = self.work / "baseline.json"
        baseline.write_text(json.dumps(full))

        def relock(contents):
            source.write_bytes(contents)
            (app / "Oil.lock").write_bytes(run(app, self.project, "lock"))

        def focused(hit, runner_hit, status=0):
            report = self.project_report(app, *args, status=status)
            keys = report["cache"]
            assert keys["hit"] is hit and keys["runner"]["hit"] is runner_hit, report
            suite = report["suite"]
            assert suite["partial"] and suite["ok"] is (status == 0), report
            assert (suite["passed"], suite["failed"]) == ((0, 1) if status else (1, 0)), report
            row, = suite["tests"]
            assert row["name"] == "test_remaining" and row["file"] == "src/main.oil", row
            assert source.read_bytes().index(b"test_remaining") == row["byte"], row
            if status:
                assert row["diagnostic"]["code"] == "E081", row
            return keys["key"], keys["runner"]["key"]

        cold, runner = focused(False, False)
        entry = cache / "oproject-v1" / runner
        intact = entry.read_bytes()
        checksum, image = intact.split(b"\n", 1)
        assert checksum.decode() == digest(runner.encode() + b"\n" + image)
        standalone = self.work / "focused"
        standalone.write_bytes(image)
        standalone.chmod(0o700)
        self.verify_image(standalone)
        assert run(app, standalone) == b"1"

        # An edit to main shifts the selected test in the same file. Neither
        # driver may touch a cached result or create a snapshot with a bad lock.
        changed = original.replace(b"Remaining stock", b"Stock")
        source.write_bytes(changed)
        stale = self.project_report(app, *args, stage="pack", status=2)
        message = b"opack: Oil.lock mismatch: src/main.oil\n"
        assert "cache" not in stale and stale["message"] == message.decode().strip(), stale
        failure = self.agent_report(app, "context", "order", stage="pack", status=2, stderr=message)
        assert "snapshot" not in failure, failure
        relock(changed)
        edited, reused = focused(False, True)
        assert cold != edited and runner == reused
        assert focused(True, True) == (edited, runner)
        patch = self.work / "stale.patch"
        failure = self.agent_report(app, "label", "Receipt", "--snapshot", token, "-o", patch,
                                    stage="snapshot", status=2)
        assert failure["message"] == "stale snapshot" and not patch.exists(), failure

        # The runner and check are separate entries. A damaged executable
        # must be rebuilt even if the current snapshot passed its check.
        entry.write_bytes(intact[:-1])
        assert focused(True, False) == (edited, runner) and entry.read_bytes() == intact

        # The selected closure is unchanged. A compiler error in main still
        # has to stop both commands before the focused runner can execute.
        relock(changed.replace(b"print(bill.quantity)", b"print(missing)"))
        rejected = self.project_report(app, *args, stage="check", status=2)
        assert "runner" not in rejected["cache"] and "suite" not in rejected, rejected
        assert rejected["check"]["diagnostics"][0]["code"] == "name", rejected
        agent = self.agent_report(app, "context", "order", stage="check", status=2)
        assert agent["detail"] == rejected["check"], agent

        # Editing the selected declaration invalidates both entries. Even
        # a warm hit must report the failed test with its current location.
        relock(changed.replace(b"quantity == 12", b"quantity == 11"))
        failed, rebuilt = focused(False, False, status=1)
        assert failed != edited and rebuilt != runner
        assert focused(True, True, status=1) == (failed, rebuilt)
        relock(original.replace(b"test_remaining", b"remaining"))
        lost = self.project_report(app, "test", "--baseline", baseline, stage="baseline", status=1)
        assert "suite" not in lost and lost["baseline"] == {
            "ok": False, "required": 3, "discovered": 2, "added": [],
            "missing": [{"name": "test_remaining", "file": "src/main.oil"}]}, lost
        return rejected["check"]


def exercise(bundle, compiler, host, checks, expected=None):
    reports = {}
    with tempfile.TemporaryDirectory() as tmp:
        flow = Workflow(bundle, compiler, host, Path(tmp))
        for name, (paths, symbol, count) in PROJECTS.items():
            app = flow.root / "examples" / name
            full = flow.application(name, paths, count, checks[name])
            stream, token = flow.queries(app, paths, symbol, full["suite"])
            results = {"suite": full["suite"], "session": stream}
            if name == "project":
                results["patch"] = flow.edit(app, full, token)
                original = bundle / "src/examples/project"
                for path in ["Oil.pack", "Oil.lock", *paths]:
                    assert (app / path).read_bytes() == (original / path).read_bytes(), path
                results["diagnostic"] = flow.focus(app, full, token)
            if expected is not None:
                for key, value in results.items():
                    if value != expected[name][key]:
                        raise RuntimeError(f"{name}: {key} differs from Linux")
            reports[name] = results
            print(f"{host} {name}: verified locked check, build, {count} tests and agent/session queries")
    print(f"{host}: verified label patch, baseline guard, stale inputs and focused cache recovery")
    return reports


def native(compiler):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        sys.exit("Requires native Apple silicon Python")
    manifest = json.loads((HERE / "manifest.json").read_bytes())
    assert manifest["linux"].keys() == manifest["checks"].keys() == PROJECTS.keys()
    exercise(HERE, compiler, MAC, manifest["checks"], manifest["linux"])
    print(f"Verified {IMAGES} signed native images against Linux cross-builds")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run without -O to enable verification")
    if len(sys.argv) == 5 and sys.argv[1] == "--stage":
        stage(*(Path(arg).absolute() for arg in sys.argv[2:]))
    elif len(sys.argv) == 3 and sys.argv[1] == "--native":
        native(Path(sys.argv[2]).absolute())
    else:
        sys.exit("Usage: verify.py --stage NEW_DIRECTORY LINUX_SEED CROSS_COMPILER | --native MAC_COMPILER")
