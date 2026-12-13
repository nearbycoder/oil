"""Exercise the checkout command and the contents of the published archives."""

from hashlib import sha256
import http.client
import io
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[2]
OIL = ROOT / "tools/oil/oil"
HOST = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[os.uname().machine]
SEED = ROOT / "seeds" / f"oil-{HOST}"
OTHER, EMULATOR = (("linux-arm64", "QEMU_AARCH64") if HOST == "linux-x64"
                   else ("linux-x64", "QEMU_X86_64"))


def digest(data):
    return sha256(data).hexdigest()


def run(*args, status=0, **kw):
    result = subprocess.run(args, capture_output=True, timeout=45, **kw)
    assert result.returncode == status, (args, result.returncode, result.stdout[:500], result.stderr)
    if not status:
        assert not result.stderr, (args, result.stderr)
    return result


def oil(*args, **kw):
    return run(OIL, *args, **kw).stdout


def rejected(*args, contains, status=2, **kw):
    result = run(OIL, *args, status=status, **kw)
    assert contains in result.stdout + result.stderr, result


def relock(project):
    (project / "Oil.lock").write_bytes(oil("lock", project))


def development(cli):
    info = json.loads(oil("info"))
    assert info["target"] == HOST and info["flags"] == ["--checked"]
    assert info["compiler"]["seedSha256"] == digest(SEED.read_bytes())
    oil("new", cli)
    rejected("new", cli, contains=b"fresh directory")
    source = cli / "src/main.oil"
    assert oil("check", source) == oil("check", "--json", "--all", "--checked", cwd=cli)
    assert oil("lock", cli) == (cli / "Oil.lock").read_bytes()
    assert json.loads(oil("graph", cli))["root"] == "app"
    assert b"greeting" in oil("doc", cli)
    assert b"fn main" in oil("format", cli, "src/main.oil")
    assert oil("run", source, "--", "--checked") == b"Hello, --checked!\n"
    assert oil("run", "--", "Sam Lee", cwd=cli) == b"Hello, Sam Lee!\n"
    oil("build", source, "-o", "raw")
    oil("build", cli, "-o", "locked")
    assert Path("raw").read_bytes() == Path("locked").read_bytes()
    rejected("build", cli, "-o", "locked", contains=b"already exists")
    oil("test", cli, "-o", "tests")
    assert run("./tests").stdout == oil("test", cli)
    with subprocess.Popen([OIL, "dev", cli, "--", "Dev"], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, bufsize=0) as proc:
        try:
            assert select.select([proc.stdout], [], [], 10)[0]
            assert json.loads(proc.stdout.readline())["passed"] == 2
            assert select.select([proc.stdout], [], [], 10)[0]
            assert proc.stdout.readline() == b"Hello, Dev!\n"
            proc.terminate()
            assert proc.wait(timeout=5) == 143
        finally:
            if proc.poll() is None:
                proc.kill()


def failures():
    # A stale seed must fail before building the driver or publishing a file.
    fake = Path("alternate/tools/oil")
    fake.mkdir(parents=True)
    shutil.copy(OIL, fake)
    shutil.copy(OIL.with_name("projects.py"), fake)
    seed = Path("alternate/seeds") / SEED.name
    seed.parent.mkdir()
    seed.write_bytes(b"wrong seed")
    shutil.copy(ROOT / "SHA256SUMS", "alternate")
    assert b"SHA256SUMS" in run(fake / "oil", "new", "failed", status=2).stderr
    assert not Path("failed").exists()

    app = Path("bad")
    oil("new", app)
    output = Path("unpublished")
    source = app / "src/main.oil"
    package = ["package", app, "-o", output, "--smoke"]
    source.write_text("fn test_fails() -> bool { false }\nfn main() -> unit {}\n")
    rejected(*package, contains=b"Oil.lock")
    relock(app)
    rejected(*package, contains=b"test_fails", status=1)
    source.write_text("""fn test_pass() -> bool { true }
fn main() -> unit needs { native, stdout } {
    let address = put_cell(99, 80);
    borrow view = packed_slice(14, 1);
    let value = packed_set(cell(99), 35);
    print(slice_len(view))
}
""")
    relock(app)
    rejected("check", app, contains=b"cannot prove write disjoint")
    rejected(*package, contains=b"cannot prove write disjoint")
    source.write_text("fn test_pass() -> bool { true }\n"
                      "fn main() -> unit needs { native, args } {\n"
                      '    if !equal(arg(0), "--pass") { process_exit(7) }\n}\n')
    relock(app)
    rejected("run", app, contains=b"", status=7)
    rejected(*package, contains=b"exit status 7")
    assert not output.exists()
    oil("package", app, "-o", "smoke.tar.gz", "--smoke", "--", "--pass")
    (app / "LICENSE").symlink_to("src/main.oil")
    rejected(*package, contains=b"regular license")
    assert not output.exists()


def registry():
    app = Path("client")
    oil("new", app)
    library = Path("math")
    library.mkdir()
    (library / "Oil.pack").write_text(
        "root math\npackage math\n  source test.oil\n  source double.oil\n")
    (library / "test.oil").write_text(
        "use double;\nfn test_double() -> bool { double(21) == 42 }\n")
    (library / "double.oil").write_text(
        "fn double(n: u64) -> u64 { wrap_add(n, n) }\n")
    (library / "LICENSE").write_text("fixture notice\n")
    (library / "ignored").write_text("unrelated file")
    relock(library)
    store = Path("registry")
    rejected("publish", app, "--version", "1.2.0", "--registry", store,
             contains=b"duplicate function")
    assert not (store / "app").exists()
    publish = ["publish", library, "--version", "1.2.0", "--registry", store]
    receipt = json.loads(oil(*publish))
    pin = receipt["sha256"]
    assert receipt["release"] == "math@1.2.0" and receipt["passed"] == 1
    rejected(*publish, contains=b"already exists")
    copy = store / "math/1.2.0"
    assert not (copy / "ignored").exists()
    add = ["add", app, "math@1.2.0", "--registry", store, "--sha256"]
    before = [(app / f).read_bytes() for f in ("Oil.lock", "Oil.pack")]
    rejected(*add, "0" * 64, contains=b"SHA-256 mismatch")
    (copy / "LICENSE").write_text("changed")
    rejected(*add, pin, contains=b"SHA-256 mismatch")
    shutil.copy(library / "LICENSE", copy)
    (copy / "double.oil").write_text("changed")
    rejected(*add, pin, contains=b"Oil.lock")
    shutil.copy(library / "double.oil", copy)
    assert before == [(app / f).read_bytes() for f in ("Oil.lock", "Oil.pack")]
    assert not (app / "vendor").exists()

    main = app / "src/main.oil"
    original = main.read_bytes()
    main.write_bytes(original + (library / "double.oil").read_bytes())
    relock(app)
    rejected(*add, pin, contains=b"duplicate function")
    assert not (app / "vendor").exists()
    main.write_bytes(original)
    relock(app)
    assert json.loads(oil(*add, pin))["passed"] == 3
    rejected(*add, pin, contains=b"already present")
    assert f"math@1.2.0 sha256 {pin}" in (app / "Oil.pack").read_text()
    shutil.rmtree(store)
    main.write_text("fn main() -> unit needs {stdout} { print(double(21)) }\n"
                    "fn test_zero() -> bool { double(0) == 0 }\n")
    relock(app)
    assert oil("run", app) == b"42\n"
    assert json.loads(oil("test", app))["passed"] == 2
    package(app, HOST, [], ["vendor/math/LICENSE"], ["--smoke"])


def directory_contents(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def plan(project, store, *specs):
    args = ["resolve", project, *specs, "--registry", store]
    result = json.loads(oil(*args))
    assert result["schema"] == "oil.resolve.v1"
    assert result["before"] == digest((project / "Oil.lock").read_bytes())
    pin = result.pop("sha256")
    assert pin == digest((json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode())
    return {**result, "sha256": pin}


def solver():
    sys.path.insert(0, str(OIL.parent))
    import registry as packages
    for spec, yes, no in [
            ("^1.2.3", ["1.2.3", "1.10.0"], ["1.2.2", "2.0.0"]),
            ("^0.2.3", ["0.2.4"], ["0.2.1", "0.3.0"]),
            ("^0.0.3", ["0.0.3"], ["0.0.4"]),
            ("~1.2.3", ["1.2.11"], ["1.3.0"]),
            ("1.*", ["1.0.0"], ["10.0.0"]),
            ("1.2.*", ["1.2.100"], ["1.21.1"]),
            ("*", ["0.0.0", "999999999.1.2"], [])]:
        assert all(packages.accepts(spec, v) for v in yes), spec
        assert not any(packages.accepts(spec, v) for v in no), spec

    class Cyclic:
        @staticmethod
        def versions(name):
            return ["2.0.0", "1.0.0"]

        @staticmethod
        def load(name, number):
            dep = {"a": "b", "b": "a"}[name]
            edges = {dep: "*"} if number == "2.0.0" else {}
            return packages.Release(name, number, "", edges, {}, [], {})

    found = packages.resolve(Cyclic(), set(), {"a": "*"})
    assert [lib.version for lib in found.values()] == ["2.0.0", "1.0.0"]
    try:
        packages.resolve(Cyclic(), set(), {"a": "2.0.0", "b": "2.0.0"})
        assert False
    except ValueError as error:
        assert "cycle: a -> b -> a" in str(error)


def failed_commit():
    # Force the last replace to fail after moving a brand-new package, a
    # replacement and a removed package. Restore all files and the old inodes.
    from unittest.mock import patch
    from registry import commit
    project, staged = Path("before"), Path("staging/project")
    for path, names in [(project, ["old", "shared"]), (staged, ["new", "shared"])]:
        for name in names:
            folder = path / "vendor" / name
            folder.mkdir(parents=True)
            (folder / "x.oil").write_text(str(path))
        for key in ["Oil.pack", "Oil.lock"]:
            (path / key).write_text(str(path))
    before = directory_contents(project)
    inodes = {name: (project / name).stat().st_ino for name in before}
    replace = Path.replace

    def interrupt(source, target):
        if source == staged / "Oil.lock":
            raise OSError("injected lock replacement failure")
        return replace(source, target)

    with patch.object(Path, "replace", interrupt):
        try:
            commit(project, staged, {"old", "new", "shared"}, manifests=True)
            assert False
        except OSError as error:
            assert "injected" in str(error)
    assert directory_contents(project) == before
    assert inodes == {name: (project / name).stat().st_ino for name in before}


def tutorial():
    root = Path("shop tutorial")
    result = run(OIL.with_name("tutorial.sh"), root)
    assert [row for row in result.stdout.splitlines() if row.isdigit()] == [
        b"445", b"445", b"446", b"445"]
    checkout, store = root / "checkout", root / "store"
    before = json.loads((root / "checkout.plan").read_bytes())
    after = json.loads((root / "update.plan").read_bytes())
    assert before["after"] == after["before"]
    assert after["changes"] == [{"name": "rates", "from": "1.2.0", "to": "1.2.1"}]
    assert after["after"] == digest((checkout / "Oil.lock").read_bytes())
    assert (root / "first-vendor/rates/rates.oil").read_bytes() != (
        checkout / "vendor/rates/rates.oil").read_bytes()
    graph = json.loads(oil("graph", checkout))
    assert [m["package"] for m in graph["modules"]] == ["rates", "invoice", "rebate", "app"]
    assert graph["packages"] == [
        {"name": "rates", "dependencies": []},
        {"name": "invoice", "dependencies": ["rates"]},
        {"name": "rebate", "dependencies": ["rates"]},
        {"name": "app", "dependencies": ["invoice", "rebate"]}]
    inventory = json.loads(oil("registry", "--registry", store))
    assert inventory["schema"] == "oil.registry.v1"
    assert [r["release"] for r in inventory["releases"]] == [
        "invoice@1.0.0", "rates@1.2.1", "rates@1.2.0", "rebate@1.0.0"]
    assert inventory["releases"][0]["requires"] == {"rates": "^1.2.0"}
    assert inventory["releases"][0]["sha256"] == json.loads(
        (root / "invoice-1.0.0.json").read_bytes())["sha256"]
    return root


def dependency_graph(root):
    app, store, rates, invoice = (root / p for p in ("checkout", "store", "rates", "invoice"))
    original = directory_contents(app)
    registry = ["--registry", store]
    install = ["install", app, "--checked", "--frozen", *registry]
    update = ["update", app, *registry, "--sha256"]

    def publish(project, version):
        return json.loads(oil("publish", project, *registry, "--version", version))

    # Frozen restores use only exact releases, even with a broken newer one.
    broken = store / "rates/9.0.0"
    broken.mkdir()
    source = app / "vendor/rates/rates.oil"
    source.unlink()
    assert json.loads(oil(*install))["passed"] == 5
    inode = source.stat().st_ino
    assert json.loads(oil(*install))["passed"] == 5 and source.stat().st_ino == inode
    assert directory_contents(app) == original
    rejected("registry", "rates", *registry, contains=b"Oil.pack")
    broken.rmdir()
    saved = source.read_bytes()
    source.write_bytes(saved + b"// changed\n")
    rejected(*install, contains=b"changed file")
    assert source.read_bytes() == saved + b"// changed\n"
    source.unlink()
    source.symlink_to((rates / "rates.oil").resolve())
    rejected(*install, contains=b"symlink")
    source.unlink()
    source.write_bytes(saved)
    extra = source.parent / "mine"
    extra.write_bytes(b"keep")
    rejected("resolve", app, *registry, contains=b"unexpected")
    assert extra.read_bytes() == b"keep"
    extra.unlink()
    changed = store / "rates/1.2.1/LICENSE"
    changed.write_text("unexpected license")
    rejected(*install, contains=b"SHA-256 mismatch")
    changed.unlink()
    lock = app / "Oil.lock"
    lock.write_bytes(original[Path("Oil.lock")].replace(b"src/main.oil", b"../main.oil"))
    rejected(*install, contains=b"source path")
    lock.write_bytes(original[Path("Oil.lock")])
    manifest = app / "Oil.pack"
    manifest.write_bytes(manifest.read_bytes().replace(b"dep rates # ^", b"dep rates # ~"))
    rejected(*install, contains=b"Oil.lock mismatch")
    relock(app)
    rejected(*install, contains=b"managed Oil.pack")
    manifest.write_bytes(original[Path("Oil.pack")])
    lock.write_bytes(original[Path("Oil.lock")])

    # A newer direct version requires an incompatible major version.
    # The highest complete solution keeps invoice 1.0.0, then rates 1.2.1.
    publish(rates, "1.10.0")
    publish(rates, "2.0.0")
    change = plan(invoice, store, "rates@2.*")
    oil("update", invoice, "rates@2.*", *registry, "--sha256", change["sha256"])
    publish(invoice, "1.1.0")
    selected = plan(app, store)
    assert selected["changes"] == []
    narrow = plan(app, store, "invoice@1.0.0")
    assert not narrow["changes"] and narrow["requirementChanges"] == [
        {"name": "invoice", "from": "^1.0.0", "to": "1.0.0"}]
    assert [p["release"] for p in selected["packages"]] == [
        "invoice@1.0.0", "rates@1.2.1", "rebate@1.0.0"]
    rejected("resolve", app, "invoice@1.1.0", *registry, contains=b"no compatible release for rates")
    rejected("resolve", app, "invoice@^1.1", *registry, contains=b"expected NAME@RANGE")
    rejected("resolve", app, "rates@1.02.0", *registry, contains=b"expected NAME@RANGE")
    rejected("resolve", app, "app@*", *registry, contains=b"already present")
    rejected("resolve", app, "x@*", "x@*", *registry, contains=b"duplicate")
    rejected("update", app, "rates@*", *registry, "--sha256", "0" * 64, contains=b"direct")
    assert json.loads(oil(*update, selected["sha256"]))["passed"] == 5
    assert directory_contents(app) == original

    # Different argument order, registry location and project location
    # produce exactly the same reviewed lock and request digest.
    clone = root / "copy"
    oil("new", clone)
    other = root / "other"
    shutil.copytree(clone, other)
    mirror = root / "mirror"
    shutil.copytree(store, mirror)
    specs = ["invoice@^1.0.0", "rebate@1.*"]
    initial = plan(clone, store, *specs)
    assert plan(other, mirror, *reversed(specs)) == initial
    assert initial["packages"] == selected["packages"]
    add = ["add", clone, *specs, *registry, "--sha256"]
    rejected(*add, "0" * 64, contains=b"SHA-256 mismatch")
    assert directory_contents(clone) == directory_contents(other)
    assert json.loads(oil(*add, initial["sha256"]))["passed"] == 6
    oil("add", other, *reversed(specs), "--registry", mirror, "--sha256", initial["sha256"])
    assert directory_contents(clone) == directory_contents(other)
    assert digest((clone / "Oil.lock").read_bytes()) == initial["after"]

    # A published digest for an exact dependency also covers its full
    # published closure. It may not silently accept new transitive versions.
    exact = root / "exact"
    oil("new", exact)
    published_pin = json.loads((root / "invoice-1.0.0.json").read_bytes())["sha256"]
    rejected("add", exact, "invoice@1.0.0", *registry, "--sha256", published_pin,
             contains=b"SHA-256 mismatch")
    pin = json.loads(oil("registry", "invoice", *registry))["releases"][0]["sha256"]
    oil("add", exact, "invoice@1.1.0", *registry, "--sha256", pin)
    assert b"rates@2.0.0" in (exact / "Oil.pack").read_bytes()

    # Inherited tests alone don't qualify a new library for publication.
    leaf = invoice / "invoice.oil"
    leaf.write_text("fn price(c: u64) -> u64 { sales_tax(c) }\n")
    relock(invoice)
    rejected("publish", invoice, "--version", "1.1.1", *registry, contains=b"own passing tests")
    assert not (store / "invoice/1.1.1").exists()

    # A stale preview, a removed test, and passing library tests that break
    # their consumers must all leave the application byte-for-byte intact.
    tax = rates / "rates.oil"
    tax.write_bytes(saved.replace(b"test_tax", b"test_replaced"))
    relock(rates)
    publish(rates, "1.2.2")
    rejected(*update, selected["sha256"], contains=b"SHA-256 mismatch")
    rejected(*update, plan(app, store)["sha256"], contains=b"remove tests: test_tax")
    tax.write_text("fn sales_tax(c: u64) -> u64 { c / 5 }\n"
                   "fn test_tax() -> bool { sales_tax(500) == 100 }\n"
                   "fn test_half_cent() -> bool { sales_tax(505) == 101 }\n")
    relock(rates)
    publish(rates, "1.2.3")
    rejected(*update, plan(app, store)["sha256"], contains=b"test_amount", status=1)
    assert directory_contents(app) == original
    assert oil("run", app) == b"446\n"


def deployment(root):
    prefix = root / "local"
    launcher = prefix / "bin/app"
    archive = root / "first.tar.gz"
    first, second = (digest((root / f"{n}.tar.gz").read_bytes()) for n in ("first", "second"))
    deploy = ["deploy", archive, "--prefix", prefix, "--sha256"]
    rollback = ["rollback", "app", "--prefix", prefix]
    link = launcher.lstat().st_ino
    rejected(*deploy, "0" * 64, contains=b"archive SHA-256 mismatch")
    again = json.loads(oil(*deploy, first))
    assert again["sha256"] == first and again["previous"] == second and not again["changed"]
    assert launcher.lstat().st_ino == link and run(launcher).stdout == b"445\n"
    assert prefix.stat().st_mode & 0o777 == 0o700

    previous = prefix / "releases/app" / second / "tree/bin/app"
    saved = previous.read_bytes()
    previous.write_bytes(b"tampered")
    rejected(*rollback, contains=b"changed file")
    previous.write_bytes(saved)
    assert run(launcher).stdout == b"445\n"
    assert json.loads(oil(*rollback))["sha256"] == second and run(launcher).stdout == b"446\n"
    current = launcher.resolve()
    current.chmod(0o600)
    rejected(*deploy, first, contains=b"metadata")
    current.chmod(0o700)
    assert run(launcher).stdout == b"446\n"
    assert json.loads(oil(*deploy, first))["previous"] == second

    other = root / "insecure"
    other.mkdir()
    other.chmod(0o755)
    separate = ["deploy", archive, "--prefix", other, "--sha256", first]
    rejected(*separate, contains=b"0700")
    other.chmod(0o700)
    (other / "bin").symlink_to(prefix.resolve())
    rejected(*separate, contains=b"real directory")
    (other / "bin").unlink()
    oil(*separate)
    rejected("rollback", "app", "--prefix", other, contains=b"no previous release")
    (other / "bin/app").unlink()
    (other / "bin/app").write_bytes(b"keep")
    rejected(*separate, contains=b"unexpected local launcher")
    assert (other / "bin/app").read_bytes() == b"keep"
    (other / "bin/app").unlink()
    rejected(*separate, contains=b"missing local launcher")

    with tarfile.open(archive) as bundle:
        files = {name: bundle.extractfile(name).read() for name in bundle.getnames()}
    for i, (mutation, error) in enumerate([
            ("digest", b"content differs"), ("checked", b"invalid oil.package"),
            ("extra", b"invalid oil.package"), ("duplicate-key", b"duplicate JSON key"),
            ("tests", b"passing, non-empty"), ("duplicate", b"invalid archive entry"),
            ("symlink", b"invalid archive entry"), ("parent", b"invalid archive entry")]):
        data = dict(files)
        manifest = json.loads(data.pop("manifest.json"))
        if mutation == "digest":
            manifest["files"]["Oil.lock"]["bytes"] += 1
        if mutation == "checked":
            manifest["flags"] = []
        if mutation == "extra":
            manifest["extra"] = True
        if mutation == "tests":
            report = json.loads(data["tests.json"])
            report["passed"] = 0
            failed = json.dumps(report).encode()
            data["tests.json"] = failed
            manifest["files"]["tests.json"] = {"bytes": len(failed), "sha256": digest(failed)}
        raw = (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode()
        data["manifest.json"] = (b'{"name":"app",' + raw[1:] if mutation == "duplicate-key" else raw)
        if mutation == "parent":
            data["../escape"] = b"untouched"
        bad = root / f"broken-{i}.tar.gz"
        with tarfile.open(bad, "w:gz") as out:
            names = list(data)
            if mutation == "duplicate":
                names.append("Oil.lock")
            for name in names:
                entry = tarfile.TarInfo(name)
                entry.mode = 0o755 if name == "bin/app" else 0o644
                if mutation == "symlink" and name == "bin/app":
                    entry.type = tarfile.SYMTYPE
                    entry.linkname = "../tests.json"
                entry.size = len(data[name])
                out.addfile(entry, io.BytesIO(data[name]))
        rejected("deploy", bad, "--prefix", prefix, "--sha256", digest(bad.read_bytes()),
                 contains=error)
    assert run(launcher).stdout == b"445\n"


def package(project, target, runner, licenses, smoke, passed=2):
    name = f"{project}-{target}"
    archive = Path(name + ".tar.gz")
    args = ["package", project, "--target", target, "-o", archive, *smoke]
    receipt = json.loads(oil(*args))
    assert receipt["target"] == target and receipt["passed"] == passed
    assert receipt["sha256"] == digest(archive.read_bytes())
    assert receipt["bytes"] == archive.stat().st_size
    with tarfile.open(archive) as bundle:
        names = {"bin/app", "Oil.lock", "tests.json", "manifest.json", *licenses}
        assert bundle.getnames() == sorted(names)
        assert all(member.isfile() and not member.mtime for member in bundle)
        assert bundle.getmember("bin/app").mode == 0o755
        data = {name: bundle.extractfile(name).read() for name in names}
    manifest = json.loads(data.pop("manifest.json"))
    assert manifest["schema"] == "oil.package.v1" and manifest["entry"] == receipt["entry"]
    assert manifest["target"] == target and manifest["flags"] == ["--checked"]
    assert manifest["compiler"]["seedSha256"] == digest(SEED.read_bytes())
    assert manifest["smoke"] == bool(smoke)
    assert manifest["files"] == {k: {"sha256": digest(v), "bytes": len(v)} for k, v in data.items()}
    assert json.loads(data["tests.json"])["passed"] == passed
    for path in ["Oil.lock", *licenses]:
        assert data[path] == (project / path).read_bytes()
    if project.name == "cli project":
        other = Path(name + "-repeat.tar.gz")
        oil("package", project, "--target", target, "-o", other, *smoke)
        rejected(*args, contains=b"already exists")
        assert other.read_bytes() == archive.read_bytes()

    clean = Path(name)
    app = (clean / "bin/app").resolve()
    app.parent.mkdir(parents=True)
    app.write_bytes(data["bin/app"])
    app.chmod(0o755)
    paths = [line[66:] for line in data["Oil.lock"].decode().splitlines()[1:]]
    direct = (clean / "direct").resolve()
    run(SEED, "build", "--checked", *paths, "-o", direct, "--target", target, cwd=project)
    assert direct.read_bytes() == app.read_bytes()
    cmd = [*runner, app]
    if project.name == "api":
        with subprocess.Popen(cmd, cwd=clean, stdout=subprocess.PIPE) as server:
            try:
                assert select.select([server.stdout], [], [], 10)[0]
                url = server.stdout.readline()
                port = int(url.split(b":")[2].split(b"/")[0])
                client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                client.request("GET", "/health")
                assert json.loads(client.getresponse().read()) == {"ok": True}
                client.close()
            finally:
                server.kill()
    elif project.name == "desktop":
        frame = run(*cmd, "--preview", cwd=clean).stdout
        assert digest(frame) == "8b166276ab15c0a53f72217ba2349d91c4ba3a40e03d09f6c9e8d08b8a703aaf"
    elif project.name == "checkout":
        assert run(*cmd, cwd=clean).stdout == b"446\n"
        native = (clean / "native").resolve()
        run(*runner, ROOT / f"seeds/oil-{target}", "build", "--checked", *paths,
            "-o", native, cwd=project)
        assert native.read_bytes() == app.read_bytes()
        if target != HOST:
            rejected("deploy", archive, "--prefix", "wrong-cpu", "--sha256", receipt["sha256"],
                     contains=f"expected a {HOST} package".encode())
            assert not Path("wrong-cpu").exists()
    elif project.name == "client":
        assert run(*cmd, cwd=clean).stdout == b"42\n"
    else:
        assert run(*cmd, "Ada", cwd=clean).stdout == b"Hello, Ada!\n"


def main():
    cli = Path("cli project")
    development(cli)
    failures()
    registry()
    solver()
    failed_commit()
    shop = tutorial()
    dependency_graph(shop)
    deployment(shop)
    print(f"oil {HOST} --checked: graph solving, frozen install, reviewed updates and rollback passed")
    for template in ("api", "desktop"):
        oil("new", template, "--template", template)
    oil("build", cli, "--target", OTHER, "-o", "cross")
    env = dict(os.environ)
    emulator = env.pop(EMULATOR, "")
    rejected("package", cli, "--target", OTHER, "-o", "missing", env=env,
             contains=EMULATOR.encode())
    targets = [(HOST, [])]
    if emulator:
        targets.append((OTHER, [emulator]))
        assert run(emulator, "./cross").stdout == b"Hello, world!\n"
    else:
        print(f"Built {OTHER}, skipped package execution without {EMULATOR}")
    for target, runner in targets:
        package(cli, target, runner, [], ["--smoke", "--", "Ada"])
        package(shop / "checkout", target, runner, [], ["--smoke"], passed=5)
        package(Path("desktop"), target, runner, ["vendor/LICENSE"], ["--smoke", "--", "--preview"])
        package(Path("api"), target, runner, ["vendor/LICENSE"], [])
        print(f"oil {target} --checked: reproducible CLI, desktop preview and API archives passed")
    assert not list(Path(os.environ["TMPDIR"]).iterdir())
    print(f"oil {HOST} --checked: source, project, dev, registry and rejection paths passed")


if __name__ == "__main__":
    if os.environ.get(EMULATOR):
        os.environ[EMULATOR] = str(Path(shutil.which(os.environ[EMULATOR]) or
                                       os.environ[EMULATOR]).resolve())
    with tempfile.TemporaryDirectory() as directory:
        os.chdir(directory)
        scratch = Path("scratch").resolve()
        scratch.mkdir()
        os.environ["TMPDIR"] = str(scratch)
        main()
