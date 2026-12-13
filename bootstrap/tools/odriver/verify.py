"""Exercise the installed binary with an empty PATH and a separate project."""
import hashlib
import http.client
import json
import os
import select
import shutil
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TMP = Path(sys.argv[1]).resolve()
TARGET = sys.argv[2]
RUNNER = [shutil.which(sys.argv[3])] if len(sys.argv) == 4 else []
BASE = TMP / TARGET
DRIVER = BASE / "odriver"
SEED = ROOT / "seeds" / ("oil-" + TARGET)
STRICT = ["--must-use", "--strict-borrows"]
EMPTY = BASE / "empty"
EMPTY.mkdir()
ENV = {"PATH": str(EMPTY)}
if RUNNER and "LD_LIBRARY_PATH" in os.environ:
    ENV["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]


def run(*cmd, status=0, cwd=EMPTY, data=b""):
    result = subprocess.run(cmd, env=ENV, cwd=cwd, input=data,
                            capture_output=True, timeout=30)
    assert result.returncode == status, (cmd, result.returncode, result.stdout[:1000], result.stderr)
    if status == 0:
        assert not result.stderr, (cmd, result.stderr)
    return result


def driver(*args, **options):
    return run(*RUNNER, DRIVER, *args, **options)


def install(name):
    return Path(shutil.copytree(ROOT / "examples" / name, BASE / name))


def relock(root, paths):
    lock = b"".join(hashlib.sha256((root / path).read_bytes()).hexdigest().encode()
                    + b"  " + path.encode() + b"\n" for path in ["Oil.pack", *paths])
    assert driver("lock", root).stdout == lock
    (root / "Oil.lock").write_bytes(lock)


def suite(root, passed, failed=0):
    status = int(failed > 0)
    image = BASE / f"suite-{root.name}-{passed}-{failed}"
    assert not driver("test", root, "-o", image).stdout
    report = run(*RUNNER, image, status=status).stdout
    if not RUNNER:
        assert driver("test", root, status=status).stdout == report
    result = json.loads(report)
    assert result["schema"] == "oil.driver.tests.v1"
    assert (result["passed"], result["failed"], result["ok"]) == (passed, failed, not failed)
    assert len(result["tests"]) == passed + failed
    return {test["name"]: test["ok"] for test in result["tests"]}


def compare(root, expected):
    lock = (root / "Oil.lock").read_bytes()
    paths = [line[66:] for line in lock.decode().splitlines()[1:]]
    original = [(root / name).read_bytes() for name in paths]
    assert driver("lock", root).stdout == lock
    check = run(*RUNNER, SEED, "check", "--json", "--all", *STRICT, *paths, cwd=root)
    assert driver("check", root).stdout == check.stdout
    direct, app = BASE / f"direct-{root.name}", BASE / f"app-{root.name}"
    run(*RUNNER, SEED, "build", *STRICT, *paths, "-o", direct, cwd=root)
    assert not driver("build", root, "-o", app).stdout
    driver("build", root, "-o", app, status=2)
    assert app.read_bytes() == direct.read_bytes()
    assert run(*RUNNER, app).stdout == expected
    docs = run(TMP / "odoc", "--all", "--markdown", *paths, cwd=root)
    assert driver("doc", root).stdout == docs.stdout
    combined = bytearray()
    for path, source in zip(paths, original):
        text = run(TMP / "ofmt", data=source).stdout
        assert driver("format", root, path).stdout == text
        combined.extend(b"// " + path.encode() + b"\n" + text)
    assert driver("format", root).stdout == combined
    assert original == [(root / name).read_bytes() for name in paths]
    assert (root / "Oil.lock").read_bytes() == lock


def rejected(*args, messages):
    result = driver(*args, status=2)
    assert not result.stdout and all(m in result.stderr for m in messages), (args, result)


def lock_failures(project):
    vendor = project / "vendor/stock/order.oil"
    saved = vendor.read_bytes()
    vendor.write_bytes(saved + b"\n")
    target = BASE / "unpublished"
    for mode in ("check", "build", "test", "format", "doc"):
        args = ("-o", target) if mode in ("build", "test") else ()
        rejected(mode, project, *args, messages=[b"package stock", b"Oil.lock", b"vendor/stock/order.oil"])
        assert not target.exists()
    # An on-disk sibling is still undeclared. It cannot enter lock generation
    # or be selected for formatting. Never reread it from the compiler.
    hidden = vendor.with_name("extra.oil")
    hidden.write_bytes(b"fn extra() -> unit {}\n")
    vendor.write_bytes(b"use extra;\n" + saved)
    for mode in ("lock", "check", "test", "doc", "format"):
        rejected(mode, project, messages=[b"package stock", b"unlisted import", b"vendor/stock/extra.oil"])
    vendor.unlink()
    vendor.symlink_to(hidden)
    rejected("check", project, messages=[b"package stock", b"symlink"])
    vendor.unlink()
    rejected("check", project, messages=[b"package stock", b"missing file"])
    vendor.write_bytes(saved)
    rejected("format", project, "vendor/stock/extra.oil", messages=[b"package counter", b"unlisted source"])
    lock = project / "Oil.lock"
    content = lock.read_bytes()
    lock.unlink()
    rejected("check", project, messages=[b"package counter", b"Oil.lock"])
    lock.write_bytes(content + b"extra\n")
    rejected("doc", project, messages=[b"package counter", b"unexpected data"])
    lock.write_bytes(content)
    with (project / "Oil.pack").open("ab") as manifest:
        manifest.write(b"# changed\n")
    rejected("check", project, messages=[b"package counter", b"Oil.lock", b"Oil.pack"])


def test_cases(tiles):
    left, right, main = paths = ["src/left.oil", "src/right.oil", "src/main.oil"]
    for path in left, right:
        with (tiles / path).open("ab") as source:
            source.write(b"\nprivate fn test_local() -> bool { false }\n")
    with (tiles / main).open("ab") as source:
        source.write(b'\n// fn test_comment() -> bool { false }\n'
                     b'fn text() -> bytes { "fn test_string() -> bool { false }" }\n'
                     b'fn test_failure() -> bool { false }\n'
                     b'fn test_later() -> bool { true }\n')
    relock(tiles, paths)
    result = suite(tiles, 5, 1)
    assert result["test_later"] and not result["test_failure"]
    assert not result.keys() & {"test_local", "test_comment", "test_string"}
    with (tiles / main).open("ab") as source:
        source.write(b"fn unreachable_private() -> u64 { edge(0) }\n")
    relock(tiles, paths)
    for mode in ("check", "build", "test"):
        args = ("-o", BASE / "bad") if mode == "build" else ()
        error = json.loads(driver(mode, tiles, *args, status=2).stdout)["diagnostics"][0]
        assert error["file"] == main and error["code"] == "name", error
        assert not (BASE / "bad").exists()


def small_projects():
    root = BASE / "library with spaces"
    root.mkdir()
    (root / "Oil.pack").write_text("root lib\npackage lib\nsource tests.oil\n")
    source = root / "tests.oil"
    source.write_bytes(b"fn test_only() -> bool { true }\n")
    relock(root, [source.name])
    assert suite(root, 1) == {"test_only": True}
    for code, expected in [
        (b"private fn test_hidden() -> bool { true }", b"no project tests"),
        (b"fn test_param(x: u64) -> bool { x == 0 }", b"expected pure"),
        (b"fn test_side() -> bool needs {stdout} { print(7); true }", b"expected pure"),
        (b"fn test_wrong() -> u64 { 42 }", b"expected pure"),
        (b"fn test_" + b"x" * 15000 + b"() -> bool { true }", b"test driver too large"),
        (b'fn test_hidden() -> bool needs {native, fs} { odriver_fork() == 0 }', b"unknown function"),
        ((ROOT / "tests/strict-spans/overlap.oil").read_bytes(), b"write overlaps borrowed slice"),
        ((ROOT / "tools/oguard/examples/conditional.oil").read_bytes(), b"discarded-result"),
    ]:
        source.write_bytes(code)
        relock(root, [source.name])
        result = driver("test", root, "-o", BASE / "bad", status=2)
        assert expected in result.stdout and not (BASE / "bad").exists(), result


def large_project():
    # An exact 3 MiB source writes through opack's entire single-file scratch,
    # including positions later used for paths, hash buckets and the ELF.
    root = BASE / "large"
    root.mkdir()
    (root / "Oil.pack").write_text("root large\npackage large\nsource data.oil\nsource main.oil\n")
    for name, n, code in (
        ("data.oil", 3 * 1024**2, b"\nfn answer() -> u64 { 42 }\n"),
        ("main.oil", 1024**2 - 1, b"\nfn main() -> unit needs {stdout} { print(answer()) }\n"),
    ):
        (root / name).write_bytes(b"//".ljust(n - len(code), b"x") + code)
    relock(root, ["data.oil", "main.oil"])
    driver("build", root, "-o", BASE / "large-app")
    assert run(*RUNNER, BASE / "large-app").stdout == b"42\n"


def expect_line(stream, contains=b""):
    assert select.select([stream], [], [], 10)[0], ("timed out", contains)
    line = stream.readline()
    assert line and contains in line, (contains, line)
    return line


def request(url, *, method="GET", path="/health", status=200, value=True):
    port = int(url.split(b":")[2].split(b"/")[0])
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        client.request(method, path)
        reply = client.getresponse()
        assert reply.status == status and reply.getheader("Content-Type") == "application/json"
        data = reply.read()
        if method == "HEAD":
            assert not data
        else:
            assert json.loads(data) == {"ok": value}, data
    finally:
        client.close()


def templates():
    rejected("new", BASE / "unknown", "--template", "bad", messages=[b"--template"])
    assert not (BASE / "unknown").exists()
    for name in ("cli", "api", "desktop"):
        root = BASE / ("new " + name)
        assert not driver("new", root, "--template", name).stdout
        rejected("new", root, "--template", name, messages=[b"fresh directory"])
        lock = (root / "Oil.lock").read_bytes()
        assert lock == driver("lock", root).stdout
        paths = [line[66:] for line in lock.decode().splitlines()[1:]]
        for path in paths:
            assert hashlib.sha256((root / path).read_bytes()).hexdigest().encode() + b"  " + path.encode() in lock
        assert (root / "src/main.oil").read_bytes() == (ROOT / "tools/odriver/templates" / f"{name}.oil").read_bytes()
        if name != "cli":
            assert (root / "vendor/LICENSE").read_text().startswith("MIT License")
        checked = run(*RUNNER, SEED, "check", "--json", "--all", "--checked", *paths, cwd=root)
        assert driver("check", root, "--checked").stdout == checked.stdout
        app, suite_image = BASE / f"{name}-app", BASE / f"{name}-suite"
        driver("test", root, "--checked", "-o", suite_image)
        report = run(*RUNNER, suite_image).stdout
        assert json.loads(report)["passed"] == 2
        if not RUNNER:
            assert driver("test", root, "--checked").stdout == report
        driver("build", root, "--checked", "-o", app)
        command = [*RUNNER, app]
        if name == "cli":
            assert run(*command).stdout == b"Hello, world!\n"
            if not RUNNER:
                assert driver("run", root, "--checked", "--", "Oil dev").stdout == b"Hello, Oil dev!\n"
        if name == "desktop":
            # Exact Crude 86bfe459 sources in manifest order and its license.
            vendored = b"".join((root / "vendor" / f).read_bytes()
                                for f in ("surface.oil", "text.oil", "x11.oil", "LICENSE"))
            assert hashlib.sha256(vendored).hexdigest() == "63bc982ad1b303e287272ad9e90f7ec2c586fe05a471071dc6bc3ed743e8891c"
            frame = run(*command, "--preview").stdout
            assert hashlib.sha256(frame).hexdigest() == "8b166276ab15c0a53f72217ba2349d91c4ba3a40e03d09f6c9e8d08b8a703aaf"
            if not RUNNER:
                assert driver("run", root, "--", "--preview").stdout == frame
        if name == "api":
            if not RUNNER:
                command = [DRIVER, "run", root]
            with subprocess.Popen(command, cwd=EMPTY, env=ENV, stdout=subprocess.PIPE) as server:
                try:
                    url = expect_line(server.stdout, b"http://127.0.0.1:")
                    request(url)
                    request(url, method="HEAD")
                    request(url, method="POST", status=405, value=False)
                    request(url, path="/missing", status=404, value=False)
                finally:
                    server.kill()
        assert lock == (root / "Oil.lock").read_bytes()


def checked_commands():
    root = BASE / "new cli"
    source = root / "src/main.oil"
    if not RUNNER:
        source.write_bytes(b'fn main() -> unit needs {args, env, stdout, native} {\n'
                           b' print(argc()); print(arg(1)); print(env("PATH")); process_exit(7) }\n')
        relock(root, ["src/main.oil"])
        out = driver("run", root, "--", "arg", "--checked", status=7).stdout
        assert out == b"2\n--checked\n" + os.fsencode(EMPTY) + b"\n"
    source.write_bytes(b"""fn test_one() -> bool { true }
fn main() -> unit needs { native, stdout } {
    let address = put_cell(99, 80);
    borrow view = packed_slice(14, 1);
    let value = packed_set(cell(99), 35);
    print(slice_len(view))
}
""")
    relock(root, ["src/main.oil"])
    driver("check", root)
    for verb in ("check", "test", "build", "run"):
        image = BASE / "checked-refusal"
        flags = ("-o", image) if verb in ("test", "build") else ()
        result = driver(verb, root, "--checked", *flags, status=2)
        assert b"cannot prove write disjoint" in result.stdout and not image.exists()
    for verb, flags in (("lock", ["--checked"]), ("run", ["extra"]), ("check", ["--checked"] * 2)):
        rejected(verb, root, *flags, messages=[b"usage"])


def watch_checked():
    # This failure occurs before execveat, so QEMU can exercise the worker,
    # signal mask, wait and shutdown paths even without binfmt support.
    root = BASE / "new cli"
    with subprocess.Popen([*RUNNER, DRIVER, "dev", root, "--checked"], cwd=EMPTY,
                          env=ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          preexec_fn=lambda: signal.signal(signal.SIGCHLD, signal.SIG_IGN),
                          bufsize=0) as proc:
        try:
            expect_line(proc.stderr, b"watching")
            expect_line(proc.stdout, b"cannot prove write disjoint")
            expect_line(proc.stderr, b"candidate rejected")
            if not RUNNER:
                # Stop while the replacement worker is in a non-terminating
                # test. A leaked child would keep the captured pipes open.
                (root / "src/main.oil").write_bytes(
                    b'fn test_spin() -> bool { while true {}; true }\nfn main() -> unit {}\n')
                assert select.select([proc.stdout], [], [], 10)[0]
                assert proc.stdout.read(1) == b"{"
            proc.terminate()
            out, err = proc.communicate(timeout=5)
            assert proc.returncode == 143 and not err, (proc.returncode, out, err)
        finally:
            if proc.poll() is None:
                proc.kill()


def watch():
    root = BASE / "new api"
    source = root / "src/main.oil"
    vendor = root / "vendor/parser.oil"
    manifest = root / "Oil.pack"
    pack = manifest.read_bytes()
    lock = root / "Oil.lock"
    original, pinned, initial = source.read_bytes(), vendor.read_bytes(), lock.read_bytes()
    args = [DRIVER, "dev", root, "--checked"]
    with subprocess.Popen(args, env=ENV, cwd=EMPTY, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, bufsize=0) as proc:
        try:
            expect_line(proc.stderr, b"watching")
            expect_line(proc.stdout, b'"passed":2')
            expect_line(proc.stderr, b"tests passed")
            url = expect_line(proc.stdout, b"http://127.0.0.1:")
            request(url)
            source.write_bytes(original + b"\nfn broken(")
            expect_line(proc.stdout, b'"diagnostics":')
            expect_line(proc.stderr, b"candidate rejected")
            request(url)
            source.write_bytes(original.replace(b"== 200 }", b"== 500 }"))
            expect_line(proc.stdout, b'"failed":1')
            expect_line(proc.stderr, b"candidate rejected")
            request(url)
            vendor.write_bytes(pinned + b"\n")
            expect_line(proc.stderr, b"Oil.lock mismatch")
            expect_line(proc.stderr, b"candidate rejected")
            request(url)
            lock.write_bytes(initial + b"\n")
            expect_line(proc.stderr, b"Oil.lock changed")
            expect_line(proc.stderr, b"candidate rejected")
            request(url)
            manifest.write_bytes(pack + b"# session changed\n")
            expect_line(proc.stderr, b"Oil.pack changed")
            expect_line(proc.stderr, b"candidate rejected")
            request(url)
            manifest.write_bytes(pack)
            expect_line(proc.stderr, b"Oil.lock changed")
            expect_line(proc.stderr, b"candidate rejected")
            vendor.write_bytes(pinned)
            expect_line(proc.stderr, b"Oil.lock changed")
            expect_line(proc.stderr, b"candidate rejected")
            lock.write_bytes(initial)
            expect_line(proc.stdout, b'"failed":1')
            expect_line(proc.stderr, b"candidate rejected")
            # Atomic replacement. Dev launches only after the restored
            # dependencies and this new set of application tests pass.
            updated = source.with_suffix(".tmp")
            updated.write_bytes(original.replace(b':true}', b':42}'))
            updated.replace(source)
            expect_line(proc.stdout, b'"passed":2')
            expect_line(proc.stderr, b"tests passed")
            next_url = expect_line(proc.stdout, b"http://127.0.0.1:")
            request(next_url, value=42)
            assert lock.read_bytes() == initial
            rejected("run", root, messages=[b"Oil.lock mismatch"])
            rejected("dev", root, messages=[b"Oil.lock mismatch"])
            proc.send_signal(signal.SIGINT)
            assert proc.wait(timeout=5) == 130
            for address in (url, next_url):
                try:
                    request(address)
                except ConnectionRefusedError:
                    continue
                raise AssertionError("dev did not release its listener")
        finally:
            if proc.poll() is None:
                proc.kill()


project = install("project")
compare(project, b"Remaining stock: 12\n")
assert suite(project, 3) == {"test_exact_stock": True, "test_shortfall": True, "test_remaining": True}
tiles = install("tiles")
compare(tiles, b"3\n")
assert suite(tiles, 4)["test_clipped"]
lock_failures(project)
test_cases(tiles)
small_projects()
large_project()
templates()
checked_commands()
watch_checked()
if not RUNNER:
    watch()
assert not list(EMPTY.iterdir())
method = "emulated applications and emitted suites" if RUNNER else "native run, dev, launched and emitted suites"
print(f"odriver {TARGET}: {method}, seed parity, format, docs, locks, templates, --checked, privacy and limits passed")
