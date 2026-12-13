"""Exercise the checkout command and the contents of the published archives."""

from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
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


def package(project, target, runner, licenses, smoke):
    name = f"{project}-{target}"
    archive = Path(name + ".tar.gz")
    args = ["package", project, "--target", target, "-o", archive, *smoke]
    receipt = json.loads(oil(*args))
    assert receipt["target"] == target and receipt["passed"] == 2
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
    assert json.loads(data["tests.json"])["passed"] == 2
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
    elif project.name == "client":
        assert run(*cmd, cwd=clean).stdout == b"42\n"
    else:
        assert run(*cmd, "Ada", cwd=clean).stdout == b"Hello, Ada!\n"


def main():
    cli = Path("cli project")
    development(cli)
    failures()
    registry()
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
