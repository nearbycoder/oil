#!/usr/bin/env python3
"""Verify a local Oil Pages stage and replay two independent offline installs."""
import argparse
from contextlib import chdir
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
import sys
import tempfile
import tomllib
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = Path.cwd()
BOOT = ROOT / "bootstrap"
sys.path[:0] = [str(BOOT / "targets/macos"), str(BOOT / "tests/targets"), str(BOOT / "tools/omac"), str(HERE)]
from adapter import router as mac_driver_router
from check_elf import check_elf
from verify_shared import execute, verify_image
import wasm

# Share DIST-1's PE import and QEMU trace checks, without running its tagged replay.
audit = runpy.run_path(str(BOOT / "tests/install-deps/verify.py"))
run, identity = audit["run"], audit["identity"]
LINUX, ARM, MAC, WIN = "linux-x64", "linux-arm64", "macos-arm64", "windows-x64"
SOURCES = ["vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"]
VENDOR, RECEIPT, MAIN = SOURCES
TESTS = ["test_exact_stock", "test_shortfall", "test_remaining"]
STRICT = ["--must-use", "--strict-borrows"]
DEMO = "fn main() -> unit needs { stdout } { print(42) }"
READINGS = BOOT / "examples/readings"
READOUT = b"Stop 0: 42 waiting\nStop 1: closed\nStop 2: 0 waiting\n"
COORDINATES = BOOT / "tests/signed-native/coordinates.oil"
FOCUS = BOOT / "tools/omac/mac-app"
FOCUS_FILES = ["Oil.pack", "src/timer.oil", "src/main.oil"]
TURN = b"-7\n-12\n"
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text())["package"]["version"]


def identity_bytes(data):
    return dict(bytes=len(data), sha256=sha256(data).hexdigest())


def stage(pages):
    revision = run("git", "rev-parse", "HEAD", cwd=ROOT).stdout.decode().strip()
    assert re.fullmatch("[0-9a-f]{40}", revision)
    assert re.fullmatch(r"0\.4\.(?:0|[1-9]\d*)(?:-(?:dev|alpha|beta|rc)(?:\.\d+)?)?", VERSION), VERSION
    assert (pages / "version.txt").read_text().strip() == revision, "wrong Pages revision"
    downloads, sums, manifests = {}, [], {}
    for key, schema, field, prefix, targets in (
        ("artifacts", "oil.install.v1", "filename", "oil-", [LINUX, ARM, MAC, WIN]),
        ("drivers", "oil.drivers.v1", "file", "odriver-", [LINUX, ARM, MAC]),
    ):
        path = pages / ("install.json" if key == "artifacts" else "drivers.json")
        manifest = json.loads(path.read_bytes())
        assert (manifest["schema"], manifest["version"], manifest["revision"]) == (
            schema, VERSION, revision), path
        assert sorted(row["target"] for row in manifest[key]) == sorted(targets), path
        manifests[path.name] = identity(path)
        for row in manifest[key]:
            target = row["target"]
            name = ("omac-" if key == "drivers" and target == MAC else prefix) + target
            if target == WIN:
                name += ".exe"
            assert row[field] == name and not (pages / name).is_symlink(), name
            data = (pages / name).read_bytes()
            digest = sha256(data).hexdigest()
            assert type(row["bytes"]) is int and len(data) == row["bytes"] > 0, name
            assert digest == row["sha256"], name
            if key == "artifacts" or "url" in row:
                assert row["url"] == f"https://nearbycoder.github.io/oil/{name}?v={digest[:12]}", name
            sums.append(f"{digest}  {name}")
            downloads[name] = data
            if key == "artifacts":
                assert manifest["example"] == DEMO
                assert row["checkArgs"] == ["check", "--json", "hello.oil"], name
                assert row["buildArgs"] == ["build", "hello.oil", "-o",
                                            "hello.exe" if target == WIN else "./hello"], name
                source = f"https://github.com/nearbycoder/oil/tree/{revision}/bootstrap"
                assert row["documentation"].startswith(source), name
        if key == "artifacts":
            compilers = {row["target"]: row for row in manifest[key]}
    assert sorted((pages / "SHA256SUMS").read_text().splitlines()) == sorted(sums), "SHA256SUMS"
    # Use the exact validated bytes for installation, even if the stage changes later.
    with tempfile.TemporaryDirectory(prefix="oil-rebuild-") as directory:
        scratch = Path(directory).resolve()
        run(ROOT / "scripts/native-downloads.sh", scratch, cwd=ROOT,
            env=dict(audit["SYSTEM"], TMPDIR=str(scratch)))
        for name, data in downloads.items():
            assert (scratch / name).read_bytes() == data, f"{name} differs from fresh staging"
    manifests["SHA256SUMS"] = identity(pages / "SHA256SUMS")
    report = dict(schema="oil.install-03.v1", version=VERSION, revision=revision, manifests=manifests,
                  downloads={name: identity_bytes(data) for name, data in downloads.items()}, targets={})
    return downloads, compilers, report


class Install:
    """One installed tool, no checkout paths in guest arguments or search path."""

    def __init__(self, root, target, name, data, runner):
        self.target, self.runner = target, runner
        self.root = root
        self.work = root / "work"
        self.work.mkdir()
        self.suffix = ".exe" if target == WIN else ""
        self.project = name != "oil"
        self.tool = ("oil" if name == "project" else name) + self.suffix
        self.images, self.calls, self.commands = {}, set(), []
        self.imports, self.locks = {}, {}
        self.env = {"PATH": str(root / "empty"), "HOME": str(root / "home"), "LC_ALL": "C"}
        (root / "empty").mkdir()
        (root / "home").mkdir()
        if target == WIN:
            self.env.update(WINEPREFIX=str(root / "prefix"), WINEDEBUG="-all",
                            WINEDLLOVERRIDES="winemenubuilder.exe=d;mscoree,mshtml=")
        elif runner:
            self.env.update(LD_LIBRARY_PATH=os.getenv("LD_LIBRARY_PATH", ""))
        path = self.work / self.tool
        path.write_bytes(data)
        path.chmod(0o700)
        self.inspect(self.tool)
        assert self.images[self.tool] == data

    def inspect(self, name):
        data = (self.work / name).read_bytes()
        if self.target == MAC:
            verify_image(data)
        elif self.target == WIN:
            libraries = audit["imports"](self.work / name)
            expected = {"KERNEL32.dll", "SHELL32.dll"} if name == self.tool else {"KERNEL32.dll"}
            assert set(libraries) == expected, name
            self.imports[name] = libraries
        else:
            check_elf(data, self.target)
        self.images[name] = data

    def call(self, *args, program=None, status=0, error=None):
        name = program or self.tool
        path = self.work / name
        if self.project and self.target == WIN and program is None:
            args = ("project", *args)
        if self.target == WIN:
            p = run(self.runner, name, *args, cwd=self.work, env=self.env, status=status)
            p.stderr = re.sub(rb"^wine: (created the configuration directory|configuration in ).*\n"
                              rb"|^ntsync: up and running\.\n", b"", p.stderr, flags=re.M)
        elif self.runner:
            trace = self.root / "trace"
            trace.unlink(missing_ok=True)
            runner = [self.runner, "-D", trace, "-strace"]
            if self.target == MAC:
                with chdir(self.work), patch.dict(os.environ, self.env, clear=True):
                    opts = {}
                    if name == "omac":
                        opts["router"] = mac_driver_router(self.root, [self.runner])
                    p = execute(self.root, runner, path.read_bytes(), args=args, **opts)
                assert p.returncode == status, (args, p)
            else:
                p = run(*runner, path, *args, cwd=self.work, env=self.env, status=status)
            creating = name == self.tool and self.project and args[:1] == ("new",)
            self.calls.update(audit["trace_calls"](trace, create_project=creating))
        else:
            p = run(path, *args, cwd=self.work, env=self.env, status=status)
        event = dict(argv=[name, *args], status=p.returncode)
        if error:
            assert not p.stdout and all(s.encode() in p.stderr for s in error), (event, p)
            event["stderr"] = p.stderr.decode().strip()
        else:
            assert not p.stderr, (event, p.stderr)
            if p.stdout.startswith(b'{"schema":'):
                event["report"] = json.loads(p.stdout)
            elif p.stdout:
                event["stdout"] = p.stdout.decode() if len(p.stdout) < 1024 else identity_bytes(p.stdout)
        self.commands.append(event)
        return p.stdout

    def build(self, name, paths, flags, demo=None):
        image = name + self.suffix
        check = demo["checkArgs"] if demo else ["check", "--json", *flags, *paths]
        build = demo["buildArgs"] if demo else ["build", *flags, *paths, "-o", image]
        report = json.loads(self.call(*check))
        assert report["schema"] == "oil.check.v1" and report["ok"] and not report["diagnostics"]
        assert not self.call(*build)
        self.inspect(image)
        assert report["imageBytes"] == len(self.images[image])

    def finish(self):
        if self.target == WIN:
            server = Path(self.runner).with_name("wineserver")
            if server.exists():
                run(server, "-w", env=self.env)
        assert not list((self.root / "empty").iterdir())

    def receipt(self):
        result = dict(commands=self.commands, locks=self.locks,
                      images={k: identity_bytes(v) for k, v in self.images.items()})
        if self.calls:
            result["guestSyscalls"] = sorted(self.calls)
        if self.imports:
            result["imports"] = self.imports
        return result


def stale(host, package, path, mode="check"):
    out = "stale-" + mode + host.suffix
    args = ["-o", out] if mode in ("build", "test") else []
    expected = ["package " + package, "Oil.lock", path]
    if host.target == WIN and mode == "check":
        report = json.loads(host.call(mode, ".", status=2))
        problem, = report["diagnostics"]
        assert not report["ok"] and problem["file"] == "Oil.lock" and all(
            s in problem["message"] for s in expected), problem
    else:
        host.call(mode, ".", *args, status=2, error=expected)
    assert not (host.work / out).exists()


def cases(host):
    """Replay the same edits everywhere. Compare every candidate lock to independent hashes."""
    work = host.work
    inputs = ["Oil.pack", "Oil.lock", *SOURCES]
    for name in inputs:
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BOOT / "examples/project" / name, work / name)
    vendor, main, lock = (work / name for name in (VENDOR, MAIN, "Oil.lock"))
    driver = host.project
    for state in ("original", "broken", "failing", "fixed"):
        if state == "broken":
            main.write_bytes(main.read_bytes().replace(b"order(20, 8)", b"reserve(20, 8)", 1))
            if driver:
                stale(host, "counter", MAIN)
        if state == "failing":
            vendor.write_bytes(vendor.read_bytes() +
                b"\nfn reserve(stock: u64, requested: u64) -> Order { order(stock, requested) }\n")
            if driver:
                modes = ["check", "build", "test"]
                if host.tool == "odriver":
                    modes.extend(["format", "doc"])
                for mode in modes:
                    stale(host, "stock", VENDOR, mode)
            elif host.target in (MAC, WIN):
                # The compiler takes explicit files and ignores the stale vendor lock.
                flags = [] if host.target == WIN else STRICT
                assert json.loads(host.call("check", "--json", *flags, *SOURCES))["ok"]
            main.write_bytes(main.read_bytes().replace(b"order(20, 8)", b"reserve(20, 8)")
                             .replace(b"quantity == 12", b"quantity == 11"))
        if state == "fixed":
            vendor.write_bytes(vendor.read_bytes().replace(b"order(stock, requested)",
                                                          b"order(stock, wrap_add(requested, 1))"))
        candidate = b"".join(f'{identity(work / name)["sha256"]}  {name}\n'.encode()
                             for name in ["Oil.pack", *SOURCES])
        if driver:
            assert host.call("lock", ".") == candidate
        if state == "original":
            assert lock.read_bytes() == candidate
        else:
            lock.write_bytes(candidate)
        host.locks[state] = identity_bytes(candidate)
        before = [(work / name).read_bytes() for name in inputs]
        yield state
        assert before == [(work / name).read_bytes() for name in inputs]
    if driver:
        (vendor.parent / "extra.oil").write_bytes(b"fn extra() -> unit {}\n")
        vendor.write_bytes(b"use extra;\n" + vendor.read_bytes())
        error = ["unlisted import", "vendor/stock/extra.oil"]
        if host.target != WIN:
            error.append("package stock")
        host.call("lock", ".", status=2, error=error)


def broken_call(host, *args):
    report = json.loads(host.call(*args, status=2))
    assert report["schema"] == "oil.check.v1" and not report["ok"]
    problem, = report["diagnostics"]
    source = (host.work / MAIN).read_bytes()
    assert problem["code"] == ("check" if host.target == WIN else "name"), problem
    assert (problem["file"], problem["byte"], problem["line"], problem["column"], problem["message"]) == (
        MAIN, source.index(b"reserve("), 4, 24, "unknown function"), problem


def output(state):
    return b"Remaining stock: 11\n" if state == "fixed" else b"Remaining stock: 12\n"


def template(host, name):
    """Use only the installed driver with an empty executable search path."""
    assert not host.call("new", name, "--template", name)
    project = host.work / name
    lock = (project / "Oil.lock").read_bytes()
    assert host.call("lock", name) == lock
    sources = [line.split()[1] for line in (project / "Oil.pack").read_text().splitlines()
               if line.startswith("  source ")]
    if name == "peek":
        # main imports input. Even when main is declared first, lock
        # and compilation order put the dependency first.
        assert sources == ["src/main.oil", "src/input.oil"]
        sources.reverse()
    assert lock == b"".join(f'{identity(project / path)["sha256"]}  {path}\n'.encode()
                            for path in ["Oil.pack", *sources])
    if name in ("api", "desktop"):
        assert (project / "vendor/LICENSE").read_text().startswith("MIT License")
    report = json.loads(host.call("check", name, "--checked"))
    assert report["ok"] and not report["diagnostics"]
    image, runner = name + "-example", name + "-suite"
    assert not host.call("build", name, "--checked", "-o", image)
    assert not host.call("test", name, "--checked", "-o", runner)
    host.inspect(image)
    host.inspect(runner)
    assert len(host.images[image]) == report["imageBytes"]
    tests = json.loads(host.call(program=runner))
    assert tests["ok"] and tests["passed"] == 2 and not tests["failed"]
    if name == "cli":
        assert host.call("Oil", program=image) == b"Hello, Oil!\n"
        if host.target == LINUX:
            assert host.call("run", name, "--checked", "--", "Oil") == b"Hello, Oil!\n"
    if name == "peek":
        assert host.call("peek/Oil.pack", program=image) == b"peek/Oil.pack byte 114\n"
    if name == "desktop":
        frame = host.call("--preview", program=image)
        assert sha256(frame).hexdigest() == "8b166276ab15c0a53f72217ba2349d91c4ba3a40e03d09f6c9e8d08b8a703aaf"
    assert (project / "Oil.lock").read_bytes() == lock


def readings(host):
    # One source exercises all three new portable features and the
    # distinction between an unavailable reading and a valid zero.
    root = host.work / "readings"
    root.mkdir()
    for name in ("Oil.pack", "Oil.lock", "src/main.oil"):
        (root / name).parent.mkdir(exist_ok=True)
        shutil.copyfile(READINGS / name, root / name)
    image = "stops" + host.suffix
    flags = [] if host.target == WIN else ["--checked"]
    if host.project:
        assert host.call("lock", "readings") == (root / "Oil.lock").read_bytes()
        assert json.loads(host.call("check", "readings", *flags))["ok"]
        assert not host.call("build", "readings", *flags, "-o", image)
        host.inspect(image)
        suite = "stops-tests" + host.suffix
        assert not host.call("test", "readings", *flags, "-o", suite)
        host.inspect(suite)
        tests = json.loads(host.call(program=suite))
        assert tests["ok"] and tests["passed"] == 2 and not tests["failed"]
        assert [row["name"] for row in tests["tests"]] == ["test_empty_platform", "test_closed_stop"]
    else:
        host.build("stops", ["readings/src/main.oil"], flags)
    assert host.call(program=image) == READOUT


def focus_lock():
    return b"".join(f'{identity(FOCUS / p)["sha256"]}  {p}\n'.encode() for p in FOCUS_FILES)


def focus(host):
    """Run the same locked timer on every native driver. Only omac sees the UI."""
    root = host.work / "focus"
    pin = focus_lock()
    if host.tool == "omac":
        assert not host.call("new", "focus", "--template", "mac-app", "--menu-bar", "--crude")
        assert (root / "Oil.lock").read_bytes() == pin
        ui = host.call("lock", "focus", "--appkit")
        assert ui == (root / "App.lock").read_bytes()
        assert b"  vendor/crude/surface.oil\n" in ui and b"  mac/accessories.oil\n" in ui
        assert json.loads(host.call("api", "--appkit"))["schema"] == "oil.mac.api.v1"
        report = json.loads(host.call("check", "focus", "--appkit", "--checked"))
        assert report["ok"] and not host.call("object", "focus", "--appkit", "--checked", "-o", "focus.o")
        obj = host.images["focus.o"] = (host.work / "focus.o").read_bytes()
        assert obj[:8] == bytes.fromhex("cffaedfe0c000001") and obj[12:16] == b"\x01\0\0\0"
        assert report["imageBytes"] == len(obj) and b"_oil_mac_v1_event\0" in obj
    else:
        (root / "src").mkdir(parents=True)
        for name in FOCUS_FILES:
            shutil.copyfile(FOCUS / name, root / name)
        (root / "Oil.lock").write_bytes(pin)
    flags = [] if host.target == WIN else ["--checked"]
    image = "countdown" + host.suffix
    if host.project:
        assert host.call("lock", "focus") == pin
        assert json.loads(host.call("check", "focus", *flags))["ok"]
        assert not host.call("build", "focus", *flags, "-o", image)
        host.inspect(image)
        suite = "countdown-tests" + host.suffix
        assert not host.call("test", "focus", *flags, "-o", suite)
        host.inspect(suite)
        tests = json.loads(host.call(program=suite))
        assert tests["ok"] and tests["passed"] == 3 and not tests["failed"]
    else:
        host.build("countdown", ["focus/" + name for name in FOCUS_FILES[1:]], flags)
    host.locks["countdown"] = identity_bytes(pin)
    assert host.call(program=image) == b"1498\n"


def coordinates(host):
    # Both direct and locked compilers must carry the signed registrations.
    root = host.work / "point"
    root.mkdir()
    (root / "Oil.pack").write_bytes(b"root point\npackage point\n  source main.oil\n")
    shutil.copyfile(COORDINATES, root / "main.oil")
    image = "turn" + host.suffix
    flags = [] if host.target == WIN else ["--checked"]
    if host.project:
        lock = "".join(f"{sha256((root / name).read_bytes()).hexdigest()}  {name}\n"
                       for name in ("Oil.pack", "main.oil")).encode()
        assert host.call("lock", "point") == lock
        (root / "Oil.lock").write_bytes(lock)
        assert json.loads(host.call("check", "point", *flags))["ok"]
        assert not host.call("build", "point", *flags, "-o", image)
        host.inspect(image)
    else:
        host.build("turn", ["point/main.oil"], flags)
    assert host.call(program=image) == TURN


def driver(host):
    focus(host)
    coordinates(host)
    readings(host)
    templates = {MAC: ("cli", "peek"), WIN: ()}
    for name in templates.get(host.target, ("cli", "api", "desktop")):
        template(host, name)
    for state in cases(host):
        if state == "broken":
            broken_call(host, "check", ".")
            for mode in ("build", "test"):
                name = state + "-" + mode + host.suffix
                if host.target == WIN:
                    host.call(mode, ".", "-o", name, status=2, error=[MAIN, "unknown function"])
                else:
                    broken_call(host, mode, ".", "-o", name)
                assert not (host.work / name).exists()
            continue
        report = json.loads(host.call("check", "."))
        assert report["ok"] and report["diagnostics"] == []
        name = state + host.suffix
        assert not host.call("build", ".", "-o", name)
        host.inspect(name)
        assert report["imageBytes"] == len(host.images[name])
        assert host.call(program=name) == output(state)
        suite = state + "-tests" + host.suffix
        assert not host.call("test", ".", "-o", suite)
        host.inspect(suite)
        failed = int(state == "failing")
        result = host.call(program=suite, status=failed)
        if host.target == LINUX:
            assert host.call("test", ".", status=failed) == result
        expected = [dict(name=t, ok=not failed or t != "test_remaining") for t in TESTS]
        assert json.loads(result) == dict(schema="oil.driver.tests.v1", passed=len(TESTS) - failed,
                                          failed=failed, ok=not failed, tests=expected)
        if state == "fixed" and host.tool == "odriver":
            formatted = host.call("format", ".", VENDOR)
            docs = host.call("doc", ".")
            assert b"fn reserve(" in formatted and b"wrap_add(requested, 1)" in formatted
            assert b"## `reserve`" in docs and b"## `test_remaining`" in docs


def compiler(host, row):
    (host.work / "hello.oil").write_text(DEMO + "\n")
    host.build("hello", [], [], demo=row)
    assert host.call(program="hello" + host.suffix) == b"42\n"
    host.call("test", ".", status=2, error=["usage"])
    focus(host)
    coordinates(host)
    readings(host)
    flags = [] if host.target == WIN else STRICT
    for state in cases(host):
        if state == "broken":
            broken_call(host, "check", "--json", *flags, *SOURCES)
            continue
        host.build(state, SOURCES, flags)
        assert host.call(program=state + host.suffix) == output(state)
        if host.target in (MAC, WIN):
            tests = test_entry(host.work, state)
            host.build(state + "-tests", [VENDOR, RECEIPT, tests], flags)
            assert host.call(program=state + "-tests" + host.suffix) == test_output(state)


def test_entry(work, state):
    # For a separate direct-compiler control, run the three known tests
    # in a separate entry file, leaving all of the locked inputs untouched.
    name = "src/" + state + "-tests.oil"
    body = (work / MAIN).read_text().replace("fn main()", "fn counter_main()")
    body += "\nfn main() -> unit needs { stdout } {\n"
    body += ";\n".join(f"print(if {test}() {{ 1 }} else {{ 0 }})" for test in TESTS)
    (work / name).write_text(body + "\n}\n")
    return name


def test_output(state):
    return b"1\n1\n0\n" if state == "failing" else b"1\n1\n1\n"


def modules(host, chrome):
    sources = ["source.oil", "binary.oil", "compile.oil"]
    for name in sources:
        shutil.copyfile(BOOT / "targets/wasm" / name, host.work / name)
    host.build("oil-wasm", sources, STRICT)
    expected = {}
    host.locks["countdown"] = identity_bytes(focus_lock())
    for name in FOCUS_FILES[1:]:
        shutil.copyfile(FOCUS / name, host.work / Path(name).name)
    for mode, flags in [("standalone", []), ("runtime", ["--runtime"])]:
        image = f"{mode}-countdown.wasm"
        assert not host.call(*flags, "--locations", "timer.oil", "main.oil", "-o", image, program="oil-wasm")
        host.images[image] = (host.work / image).read_bytes()
        expected[image] = "1498\n"
    for stem, source, output_bytes in [("stops", READINGS / "src/main.oil", READOUT),
                                       ("turn", COORDINATES, TURN)]:
        path = stem + ".oil"
        shutil.copyfile(source, host.work / path)
        for mode, flags in [("standalone", []), ("runtime", ["--runtime"])]:
            image = f"{mode}-{stem}.wasm"
            assert not host.call(*flags, "--locations", path, "-o", image, program="oil-wasm")
            host.images[image] = (host.work / image).read_bytes()
            expected[image] = output_bytes.decode()
    for state in cases(host):
        main = (host.work / MAIN).read_bytes()
        offset = sum((host.work / path).stat().st_size + 1 for path in (VENDOR, RECEIPT))
        names = [(state, MAIN, output(state))]
        if state != "broken":
            names.append((state + "-tests", test_entry(host.work, state), test_output(state)))
        for label, entry, stdout in names:
            # The generator has no import resolver. Keep the first line's
            # width intact so both positions still address the original call.
            source = (host.work / entry).read_bytes()
            directive = b"use receipt;"
            assert source.startswith(directive)
            flat = label + ".oil"
            (host.work / flat).write_bytes(b" " * len(directive) + source[len(directive):])
            for mode, flags in [("standalone", []), ("runtime", ["--runtime"])]:
                args = [*flags, "--locations", VENDOR, RECEIPT]
                if label == "original":
                    bad = mode + "-import.wasm"
                    host.call(*args, MAIN, "-o", bad, program="oil-wasm", status=2,
                              error=[f"input 3:1:1: fn {offset}\n"])
                    assert not (host.work / bad).exists()
                image = f"{mode}-{label}.wasm"
                args.extend([flat, "-o", image])
                if state == "broken":
                    at = offset + main.index(b"reserve(")
                    host.call(*args, program="oil-wasm", status=2,
                              error=[f"input 3:4:24: unknown function {at}\n"])
                    assert not (host.work / image).exists()
                else:
                    assert not host.call(*args, program="oil-wasm")
                    host.images[image] = (host.work / image).read_bytes()
                    expected[image] = stdout.decode()
    return wasm.exercise(host.root, host.images, expected, chrome)


def runner(variable, names, required):
    for name in ([os.environ[variable]] if variable in os.environ else names):
        path = shutil.which(name)
        if path:
            return str(Path(path).absolute())
    if required or variable in os.environ:
        raise SystemExit(f"Set {variable} to an executable path")


def install(target, emulator, chrome, downloads, compilers):
    cpu = LINUX if target == "wasm" else target
    auxiliary = {MAC: "omac", WIN: "project"}.get(target, "odriver")
    tools = ["oil"] if target == "wasm" else ["oil", auxiliary]
    results, images = {}, {}
    for tool in tools:
        download = compilers[cpu]["filename"] if tool in ("oil", "project") else tool + "-" + cpu
        with tempfile.TemporaryDirectory(prefix=f"oil-{target}-{tool}-") as tmp:
            host = Install(Path(tmp).resolve(), cpu, tool, downloads[download], emulator)
            try:
                if target == "wasm":
                    results["modules"] = modules(host, chrome)
                elif tool == "oil":
                    compiler(host, compilers[cpu])
                else:
                    driver(host)
                results[tool] = host.receipt()
                images[tool] = host.images
            finally:
                host.finish()
    if auxiliary in tools:
        assert results["oil"]["locks"] == results[auxiliary]["locks"]
        for state in ("countdown", "stops", "turn", "original", "failing", "fixed"):
            name = state + (".exe" if target == WIN else "")
            assert images["oil"][name] == images[auxiliary][name], (target, state)
    return results, images


def verify(pages, full):
    downloads, compilers, report = stage(pages)
    qemu = runner("QEMU_AARCH64", ["qemu-aarch64"], full)
    wine = runner("WINE", ["wine", "wine64"], full)
    chrome = runner("CHROME", ["chromium", "chromium-browser", "google-chrome-stable",
                               "google-chrome", "chrome-headless-shell"], full)
    report["verification"] = {"host": LINUX, "python": platform.python_version(),
                              "node": run("node", "--version").stdout.decode().strip()}
    for name, path in [("qemu", qemu), ("wine", wine), ("chromium", chrome)]:
        if path:
            env = audit["EMU"] if name == "qemu" else audit["SYSTEM"]
            report["verification"][name] = run(path, "--version", env=env).stdout.decode().splitlines()[0]
    report["dependencies"] = json.loads((HERE / "dependencies.json").read_bytes())
    targets = [(LINUX, "native", None), (ARM, "QEMU AArch64", qemu),
               (MAC, "Darwin adapter on QEMU AArch64", qemu), (WIN, "Wine", wine),
               ("wasm", "Node + Chromium" if chrome else "Node", None)]
    for target, method, emulator in targets:
        if target in (ARM, MAC, WIN) and not emulator:
            print(f"SKIP {target} execution, missing {method}")
            report["targets"][target] = {"execution": "skipped"}
            continue
        if target == "wasm" and not chrome:
            print("SKIP browser replay, set CHROME")
        first, images = install(target, emulator, chrome, downloads, compilers)
        second, rebuilt = install(target, emulator, chrome, downloads, compilers)
        assert images == rebuilt, f"{target} binary mismatch between fresh installs"
        assert first == second, f"{target} replay mismatch"
        report["targets"][target] = dict(execution=method, installs=2, results=first)
        assert first["oil"]["locks"] == report["targets"][LINUX]["results"]["oil"]["locks"]
        print(f"{target} ({method}): identical images and reports from two fresh installs", flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pages", type=Path, help="local Pages staging directory for this revision")
    parser.add_argument("--full", action="store_true", help="require QEMU AArch64, Wine and Chromium")
    parser.add_argument("--record", metavar="NEW.json", type=Path, help="save a full receipt to a fresh path")
    options = parser.parse_args()
    if not __debug__ or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("use Linux x64 and Python without -O")
    if options.record and options.record.exists():
        parser.error(f"report already exists at {options.record}")
    report = verify(options.pages.resolve(), options.full or bool(options.record))
    if options.record:
        with options.record.open("x") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
            stream.write("\n")
