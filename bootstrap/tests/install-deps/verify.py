#!/usr/bin/env python3
"""Reproduce the v0.2.0 installation audit from local Git objects on Linux."""

import argparse
from contextlib import chdir
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TAG = "v0.2.0"
REVISION = "7f8c078f3cdfca4fc3184e1ba5fbecab2998840d"
LINUX = "linux-x64"
ARM = "linux-arm64"
MAC = "macos-arm64"
WIN = "windows-x64"
MODULES = ["vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"]
TESTS = ["test_exact_stock", "test_shortfall", "test_remaining"]
SUITE = ["tools/oindex/scan.oil", "tools/oindex/declarations.oil", "tools/oindex/buffer.oil",
         "lib/json/strings.oil", "lib/json/parse.oil", "lib/json/navigation.oil",
         "lib/json/values.oil", "tools/oproject/baseline.oil", "tools/oproject/suite.oil"]
COMMON = {"oaddr", "odoc", "ofmt", "oindex", "olint", "opack"}
SYSTEM = {"PATH": os.defpath, "LC_ALL": "C"}
EMPTY = {"PATH": "/nonexistent", "LC_ALL": "C"}
EMU = dict(EMPTY, LD_LIBRARY_PATH=os.getenv("LD_LIBRARY_PATH", ""))


def run(*cmd, cwd=None, env=SYSTEM, data=b"", status=0):
    if cmd[0] in ("git", "node", "llvm-readobj"):
        # The verifier's tools can live outside the system PATH used by Oilbox.
        path = shutil.which(cmd[0])
        if not path:
            raise SystemExit(f"Verification requires {cmd[0]} on PATH")
        cmd = (str(Path(path).absolute()), *cmd[1:])
    p = subprocess.run(cmd, cwd=cwd, input=data, capture_output=True, env=env, timeout=90)
    assert p.returncode == status, (cmd, p.returncode, p.stderr[:500], p.stdout[:500])
    return p


def identity(image):
    data = image.read_bytes()
    return {"bytes": len(data), "sha256": sha256(data).hexdigest()}


def stage(tmp):
    # No working tree files or live install URLs enter the release replay.
    def git(*args):
        return run("git", *args, cwd=ROOT, env=dict(SYSTEM, GIT_NO_LAZY_FETCH="1")).stdout

    assert git("rev-parse", TAG + "^{commit}").decode().strip() == REVISION
    blob = git("archive", REVISION, "bootstrap", "scripts", "site/view.mjs", "Cargo.toml",
               "docs/releases/v0.2.0.md")
    with tarfile.open(fileobj=io.BytesIO(blob)) as archive:
        archive.extractall(tmp, filter="data")
    notes = (tmp / "docs/releases/v0.2.0.md").read_text()
    pins = {name: {"bytes": int(size), "sha256": digest} for name, size, digest in
            re.findall(r"`(oil-[\w.-]+)` \| (\d+) \| `([0-9a-f]{64})`", notes)}
    assert len(pins) == 4
    for target in (LINUX, ARM, MAC):
        name = "oil-" + target
        assert identity(tmp / "bootstrap/seeds" / name) == pins[name]
    downloads = tmp / "downloads"
    downloads.mkdir()
    run("scripts/native-downloads.sh", downloads, cwd=tmp, env=dict(SYSTEM, TMPDIR=str(tmp)))
    panel = run("node", "--input-type=module", "-e",
                "import {installation} from './scripts/installs.mjs'; "
                "console.log(installation('downloads', process.argv[1]))", REVISION, cwd=tmp).stdout
    for token in (b"curl -fsSL", b"sha256sum", b"shasum -a 256", b"Invoke-WebRequest", b"Get-FileHash"):
        assert token in panel
    manifest = json.loads((downloads / "install.json").read_bytes())
    assert (manifest["schema"], manifest["version"], manifest["revision"]) == (
        "oil.install.v1", TAG[1:], REVISION)
    artifacts = {a["target"]: a for a in manifest["artifacts"]}
    assert len(manifest["artifacts"]) == 4 and set(artifacts) == {LINUX, ARM, MAC, WIN}
    for target, row in artifacts.items():
        name = "oil-" + target + (".exe" if target == WIN else "")
        assert row["filename"] == name
        assert identity(downloads / name) == pins[name] == {k: row[k] for k in pins[name]}
    return artifacts, manifest["example"]


def oilbox(boot, tmp):
    box = boot / "tools/oilbox/oilbox"
    prefix = tmp / "prefix"
    catalog = json.loads(run(box, "list").stdout)
    installed = run(box, "install", "--prefix", prefix).stdout
    assert run(box, "manifest", "--prefix", prefix).stdout == installed
    assert (prefix / "manifest.json").read_bytes() == installed
    manifest = json.loads(installed)
    assert catalog["schema"] == "oil.tools.catalog.v1" and manifest["schema"] == "oil.tools.v1"
    assert manifest["host"] == catalog["host"] == LINUX
    tools = manifest["tools"]
    assert set(tools) == set(catalog["tools"]) == COMMON | {"ocycle", "olsp"}
    for name, row in tools.items():
        program, = map(Path, row["command"])
        assert program.is_relative_to(prefix) and program.name == name
        assert identity(program)["sha256"] == row["sha256"]
    # A valid receipt and working binary alone cannot satisfy manifest.
    source = boot / "tools/ofmt/main.oil"
    source.rename(tmp / "held")
    failure = run(box, "manifest", "--prefix", prefix, status=1)
    assert not failure.stdout and b"tools/ofmt/main.oil" in failure.stderr
    (tmp / "held").rename(source)
    return tools, failure.stderr.decode().strip().replace(str(boot), "bootstrap")


def checkout(boot, tmp, tools):
    """Observe successful and failing checkout calls with a finite executable search path."""
    driver = boot / "tools/oproject/oproject"
    project = "examples/project"
    missing = {}
    for script, command, name in [(driver, "check", "bash"), (boot / "tools/oilbox/oilbox", "list", "python3")]:
        failed = run(script, command, cwd=boot, env=EMPTY, status=127)
        assert name.encode() in failed.stderr
        missing[script.name] = {"status": failed.returncode, "missing": name}

    search = tmp / "path"
    search.mkdir()
    env = {"PATH": str(search), "LC_ALL": "C", "TMPDIR": str(tmp), "LOG": str(tmp / "log")}
    commands = ("bash uname dirname mktemp rm mkdir cp mv link wc mkfifo sha256sum "
                "stat cat chmod tail sed").split()
    for name in commands:
        actual = shutil.which(name, path=os.defpath)
        assert actual, name
        wrapper = search / name
        wrapper.write_text(f'#!/bin/sh\necho {name} >> "$LOG"\nexec {shlex.quote(actual)} "$@"\n')
        wrapper.chmod(0o700)
    observed = {}

    def measured(label, *args):
        log = Path(env["LOG"])
        log.write_bytes(b"")
        p = run(*args, cwd=boot, env=env)
        assert not p.stderr, p.stderr
        observed[label] = sorted(set(log.read_text().splitlines()))
        return p.stdout

    # Oilbox resets PATH internally. Replay its script recipes independently
    # and require byte-for-byte agreement with the real prefix.
    for row in tools.values():
        if row["build"][0].endswith(".sh"):
            script, output, host = row["build"]
            measured(script, boot / script, tmp / output, host)
            assert identity(tmp / output)["sha256"] == row["sha256"]

    def invoke(command, *args):
        label = " ".join(["oproject", command, project, *args])
        out = measured(label, driver, command, project, *args)
        if command == "lock":
            assert out == (boot / project / "Oil.lock").read_bytes()
            return
        report = json.loads(out)
        assert report["ok"] and report["locked"]
        if command == "test":
            assert [t["name"] for t in report["suite"]["tests"]] == TESTS
            assert report["suite"]["passed"] == len(TESTS)
        if command == "build":
            output = boot / args[args.index("-o") + 1]
            assert report["artifact"] == identity(output)
            assert run(output, env=EMPTY).stdout == b"Remaining stock: 12\n"
        return report

    invoke("lock")
    invoke("check")
    invoke("check", "--must-use", "--strict-borrows")
    invoke("test", "--timeout", "5")
    invoke("build", "-o", "../counter")
    for i in range(2):
        report = invoke("build", "--cache-dir", "../cache", "-o", f"../cached{i}")
        assert report["cache"]["hit"] is bool(i)
    (search / "mktemp").unlink()
    (tmp / "log").write_bytes(b"")
    failed = run(driver, "check", project, cwd=boot, env=env, status=2)
    assert b"mktemp" in failed.stderr and json.loads(failed.stdout)["stage"] == "bootstrap"
    assert "sed" in (tmp / "log").read_text().splitlines()
    missing["oproject check"] = {"status": 2, "missing": "mktemp", "report": json.loads(failed.stdout)}
    return {"pathCommands": observed, "missingDependencies": missing,
            "oilboxInterpreter": ["/usr/bin/env", "python3"],
            "oprojectInterpreter": ["/usr/bin/env", "bash"]}


def cross_tools(boot, tmp, tools):
    mac = tmp / "darwin"
    run(boot / "targets/macos/rebuild.sh", mac, cwd=boot)
    assert (mac / "oil-macos").read_bytes() == (tmp / "downloads/oil-macos-arm64").read_bytes()
    reference = runpy.run_path(str(boot / "tools/oilbox/verify.py"))["reference_build"]
    sources = {name: [p for p in row["inputs"] if p.endswith(".oil")]
               for name, row in tools.items() if name in COMMON}
    sources["suite"] = SUITE
    for target in (LINUX, ARM, MAC):
        dest = tmp / target
        dest.mkdir()
        for name in sorted(tools):
            if target == MAC:
                if name in COMMON:
                    run(mac / "oil-cross", "build", *sources[name], "-o", dest / name, cwd=boot)
            elif target == ARM:
                reference(name, LINUX, ARM, dest / name)
            else:
                shutil.copy2(tools[name]["command"][0], dest / name)
        compiler = mac / "oil-cross" if target == MAC else boot / "seeds/oil-linux-x64"
        flags = [] if target == MAC else ["--target", target]
        run(compiler, "build", *SUITE, "-o", dest / "suite", *flags, cwd=boot)
    return sources


def imports(path):
    listing = run("llvm-readobj", "--coff-imports", path).stdout.decode()
    assert "Format: COFF-x86-64" in listing
    libraries = {}
    for block in listing.split("Import {")[1:]:
        name = re.search(r"Name: (\S+)", block)[1]
        libraries[name] = re.findall(r"Symbol: (\w+) ", block)
    assert libraries.keys() <= {"KERNEL32.dll", "SHELL32.dll"} and libraries["KERNEL32.dll"]
    assert not any(f.startswith(("CreateProcess", "LoadLibrary", "ShellExecute", "WinExec"))
                   for functions in libraries.values() for f in functions)
    return libraries


def trace_calls(path, *, create_project=False):
    calls = set()
    for line in path.read_text().splitlines():
        match = re.match(r"^\d+ (\w+)\(", line)
        assert match, line
        calls.add(match[1])
        if match[1] in {"open", "openat", "statx", "newfstatat", "fstatat", "mkdirat"}:
            operand = re.search(r'"([^"]+)"', line)
            assert operand and not Path(operand[1]).is_absolute() and ".." not in Path(operand[1]).parts, line
    if create_project:
        assert "mkdirat" in calls, calls
    assert "exit" in calls and calls <= {
        "madvise", "mmap", "munmap", "exit", "open", "openat", "close", "read", "write",
        "dup2", "dup3", "fcntl", "lseek", "newfstatat", "statx", "fstatat", "clock_gettime",
    } | ({"mkdirat"} if create_project else set()), calls
    return calls


class Host:
    """One new working directory. All guest command paths and file operands are relative."""

    def __init__(self, tmp, row, mode, runner=None):
        self.tmp, self.row, self.mode, self.runner = tmp, row, mode, runner
        self.target = row["target"]
        self.suffix = ".exe" if self.target == WIN else ""
        self.work = tmp / mode
        self.work.mkdir()
        self.images, self.commands, self.calls = {}, {}, {}
        self.compiler = "oil" + self.suffix
        shutil.copy2(tmp / "downloads" / row["filename"], self.work / self.compiler)
        self.inspect(self.compiler)
        if self.target == WIN and runner:
            home = tmp / "home"
            home.mkdir()
            self.wine_env = dict(EMPTY, HOME=str(home), WINEPREFIX=str(tmp / "wineprefix"),
                                 WINEDEBUG="-all", WINEDLLOVERRIDES="winemenubuilder.exe=d;mscoree,mshtml=")

    def inspect(self, name):
        path = self.work / name
        info = identity(path)
        if self.target == WIN:
            info["imports"] = imports(path)
        elif self.target == MAC:
            from verify_shared import verify_image
            verify_image(path.read_bytes())
        else:
            from check_elf import check_elf
            check_elf(path.read_bytes(), self.target)
        self.images[name] = info

    def call(self, label, program, *args, data=b"", status=0):
        assert label not in self.commands
        path = self.work / program
        trace = self.tmp / "trace"
        if self.target == WIN:
            p = run(self.runner, program, *args, cwd=self.work, env=self.wine_env,
                    data=data, status=status)
            # Only Wine's initial prefix setup and sync notice are outside guest stderr.
            p.stderr = re.sub(rb"^wine: (created the configuration directory|configuration in ).*\n"
                              rb"|^ntsync: up and running\.\n", b"", p.stderr, flags=re.M)
        elif self.runner:
            trace.unlink(missing_ok=True)
            runner = [self.runner, "-D", trace, "-strace"]
            if self.target == MAC:
                from verify_shared import execute
                with chdir(self.work), patch.dict(os.environ, EMU, clear=True):
                    p = execute(self.tmp, runner, path.read_bytes(), args=args, data=data)
                assert p.returncode == status, (label, p)
            else:
                p = run(*runner, path, *args, cwd=self.work, env=EMU, data=data, status=status)
            self.calls.setdefault(program, set()).update(trace_calls(trace))
        else:
            p = run(path, *args, cwd=self.work, env=EMPTY, data=data, status=status)
        event = {"argv": [program, *args], "status": p.returncode}
        if data:
            event["stdinSha256"] = sha256(data).hexdigest()
        if status:
            if p.stdout:
                assert not p.stderr
                event["diagnostic"], = json.loads(p.stdout)["diagnostics"]
            else:
                assert p.stderr, label
                event["stderr"] = p.stderr.decode().strip()
        else:
            assert not p.stderr, (label, p.stderr)
        self.commands[label] = event
        return p.stdout

    def build(self, label, sources, flags=()):
        if label == "hello":
            check, build = self.row["checkArgs"], self.row["buildArgs"]
        else:
            check = ["check", "--json", *flags, *sources]
            build = ["build", *flags, *sources, "-o", label + self.suffix]
        report = json.loads(self.call(label + "Check", self.compiler, *check))
        assert report["schema"] == "oil.check.v1" and report["ok"] and not report["diagnostics"]
        assert not self.call(label + "Build", self.compiler, *build)
        self.inspect(label + self.suffix)
        assert report["imageBytes"] == self.images[label + self.suffix]["bytes"]

    def demo(self, example):
        (self.work / "hello.oil").write_text(example + "\n")
        self.build("hello", ["hello.oil"])
        assert self.call("helloRun", "hello" + self.suffix) == b"42\n"
        self.commands["helloRun"]["stdout"] = "42\n"
        self.call("missingInput", self.compiler, "check", "--json", "missing.oil", status=2)
        assert self.commands["missingInput"]["diagnostic"]["code"] == "io"
        self.call("missingDriver", self.compiler, "test", ".", status=2)
        assert "usage" in self.commands["missingDriver"]["stderr"]

    def windows_sources(self, sources):
        # Oilbox has no Windows install. Try the same ordered Oil inputs separately.
        for name, paths in sources.items():
            for src in paths:
                dst = self.work / src
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.tmp / "bootstrap" / src, dst)
            if name in ("oindex", "olint"):
                self.build(name, paths)
            else:
                self.call(name + "Check", self.compiler, "check", "--json", *paths, status=2)

    def lock(self, project):
        assert self.call("lock", "opack", "lock", ".") == (project / "Oil.lock").read_bytes()
        graph = json.loads(self.call("graph", "opack", "graph-locked", "."))
        assert [m["path"] for m in graph["modules"]] == MODULES
        snapshot = self.call("snapshot", "opack", "snapshot-locked", ".")
        assert snapshot == b"".join(name.encode() + b"\0" + (project / name).read_bytes() + b"\0"
                                    for name in MODULES) + b"\0"

    def project(self):
        project = self.tmp / "bootstrap/examples/project"
        for name in ["Oil.pack", "Oil.lock", *MODULES]:
            path = self.work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(project / name, path)
        if self.target != WIN:
            self.lock(project)
        flags = [] if self.target == WIN else ["--must-use", "--strict-borrows"]
        self.build("counter", MODULES, flags)
        output = self.call("counterRun", "counter" + self.suffix)
        assert output == b"Remaining stock: 12\n"
        self.commands["counterRun"]["stdout"] = output.decode()
        index = json.loads(self.call("index", "oindex" + self.suffix, "--name", "order", *MODULES))
        assert index["declarations"][0]["name"] == "order"
        lint = json.loads(self.call("lint", "olint" + self.suffix, "--json", *MODULES))
        assert lint["ok"] and lint["diagnostics"] == []
        if self.target == WIN:
            return

        raw = (self.work / MODULES[0]).read_bytes()
        formatted = self.call("format", "ofmt", data=raw)
        assert formatted != raw and b"fn order(" in formatted
        assert not self.call("formatCheck", "ofmt", "--check", data=formatted)
        docs = json.loads(self.call("document", "odoc", "--all", "--search", "order", *MODULES))
        assert docs["functions"][0]["name"] == "order"
        (self.work / "formatted.oil").write_bytes(formatted)
        diff = json.loads(self.call("api", "odoc", "--diff", "--all", MODULES[0], "formatted.oil"))
        assert diff["compatible"] and diff["changeCount"] == 0 and diff["beforeCount"] == 3

        # Test discovery and reporting need an extra checkout-only Oil executable.
        suite = self.tmp / self.target / "suite"
        shutil.copy2(suite, self.work / "suite")
        self.inspect("suite")
        entry = self.call("prepare", "suite", "prepare", *MODULES).decode().strip()
        assert entry == MODULES[-1]
        (self.work / ".suite.oil").replace(self.work / entry)
        self.build("tests", MODULES, flags)
        (self.work / ".results").write_bytes(self.call("testsRun", "tests"))
        shutil.copyfile(project / entry, self.work / entry)
        report = json.loads(self.call("results", "suite", "results", *MODULES,
                                      data=(self.work / ".rows").read_bytes()))
        names = [t["name"] for t in report["tests"]]
        assert names == TESTS and report["passed"] == len(TESTS) and report["ok"]
        self.commands["results"]["passed"] = names

        (self.work / MODULES[0]).write_bytes(raw + b"\n")
        # Source-only compilation ignores the now-stale lock.
        result = self.call("uncheckedLock", self.compiler, "check", "--json", *flags, *MODULES)
        assert json.loads(result)["ok"]
        self.call("stale", "opack", "snapshot-locked", ".", status=2)
        assert "Oil.lock mismatch: vendor/stock/order.oil" in self.commands["stale"]["stderr"]
        (self.work / MODULES[0]).write_bytes(raw)
        (self.work / "src/ghost.oil").write_bytes(b"fn ghost()->unit{}\n")
        (self.work / entry).write_bytes(b"use ghost;\n" + (project / entry).read_bytes())
        self.call("undeclared", "opack", "snapshot-locked", ".", status=2)
        assert "unlisted import: src/ghost.oil" in self.commands["undeclared"]["stderr"]

    def linux(self):
        models = ["fixed.oil", "counter.oil"]
        for name in models:
            shutil.copyfile(self.tmp / "bootstrap/models" / name, self.work / name)
        check = json.loads(self.call("modelCheck", "oil", "check", "--json", *models))
        assert check["ok"]
        self.call("modelBuild", "oil", "model", *models, "-o", "replay", "--target", self.target)
        self.inspect("replay")
        token = "oil1.Counter.01009000050101000017"
        replay = json.loads(self.call("modelRun", "replay", "--replay", token))
        assert replay["ok"] and replay["replay"] == token and replay["checkedSteps"] == 4

        body = b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"capabilities":{}}}'
        response = self.call("initialize", "olsp", data=b"Content-Length: %d\r\n\r\n" % len(body) + body)
        assert json.loads(response.split(b"\r\n\r\n")[1])["result"]["capabilities"]["hoverProvider"]
        invoice = ["main.oil", "totals.oil", "fees.oil"]
        for name in invoice:
            shutil.copyfile(self.tmp / "bootstrap/tools/ocycle/examples/invoice" / name, self.work / name)
        pin = self.call("cycleSnapshot", "ocycle", "snapshot", *invoice).decode().strip()
        assert re.fullmatch(r"[0-9a-f]{64}", pin)
        trace = self.call("cycle", "oil", "check", "--json", "--detail", invoice[0], status=2)
        context = json.loads(self.call("explain", "ocycle", "context", pin, *invoice, data=trace))
        assert context["ok"] and context["backEdge"]["caller"] == "shipping"

    def navigation(self):
        args = ["build", "--map", "hello.map", "hello.oil", "-o", "mapped"]
        if self.target == MAC:
            self.call("missingMapWriter", self.compiler, *args, status=2)
            assert not (self.work / "mapped").exists() and not (self.work / "hello.map").exists()
            for name in ("mapped", "hello.map"):
                shutil.copyfile(self.tmp / "native" / name, self.work / name)
        else:
            self.call("map", self.compiler, *args, "--target", self.target)
            assert (self.work / "mapped").read_bytes() == (self.work / "hello").read_bytes()
            self.linux()
        listing = self.call("mapRead", "oaddr", "--image", "mapped", "--functions", "hello.map")
        assert b"\tmain\thello.oil:" in listing, listing

    def exercise(self, example, sources):
        self.demo(example)
        if self.target == WIN:
            self.windows_sources(sources)
            for folder in ("lib", "targets", "tools"):
                shutil.rmtree(self.work / folder)
        else:
            for image in (self.tmp / self.target).iterdir():
                if image.name != "suite":
                    shutil.copy2(image, self.work / image.name)
                    self.inspect(image.name)
            self.navigation()
        self.project()
        return {"execution": self.mode, "images": self.images, "commands": self.commands,
                "guestSyscalls": {name: sorted(calls) for name, calls in self.calls.items()}}


def wasm(boot, tmp):
    # The generator is checkout-only. A module needs a host even when it imports nothing.
    sources = ["targets/wasm/source.oil", "targets/wasm/binary.oil", "targets/wasm/compile.oil"]
    generator = tmp / "oil-wasm"
    run(boot / "seeds/oil-linux-x64", "build", *sources, "-o", generator, cwd=boot, env=EMPTY)
    host = """
        import {readFileSync} from 'node:fs';
        const mod = new WebAssembly.Module(readFileSync(process.argv[1]));
        const bytes = [];
        const instance = new WebAssembly.Instance(mod, {oil:{emit_byte:b=>bytes.push(b)}});
        instance.exports.main();
        console.log(JSON.stringify({imports:WebAssembly.Module.imports(mod),
                                    stdout:Buffer.from(bytes).toString()}));
    """
    result = {}
    for mode, flags in [("standalone", []), ("runtime", ["--runtime"])]:
        module = mode + ".wasm"
        args = [*flags, "hello.oil", "-o", module]
        run(generator, *args, cwd=tmp / "native", env=EMPTY)
        report = json.loads(run("node", "--input-type=module", "-e", host, module,
                                cwd=tmp / "native").stdout)
        assert report == {"imports": [{"module": "oil", "name": "emit_byte", "kind": "function"}],
                          "stdout": "42\n"}
        result[mode] = {"argv": ["oil-wasm", *args], **report}
    return result


def audit(tmp, full):
    emu = {}
    for key, default in [("QEMU_AARCH64", "qemu-aarch64"), ("QEMU_X86_64", "qemu-x86_64"),
                         ("WINE", "wine")]:
        command = os.getenv(key, default)
        path = shutil.which(command)
        if not path and (key in os.environ or full):
            raise SystemExit(f"Set {key} to an executable path")
        emu[key] = str(Path(path).absolute()) if path else None

    artifacts, example = stage(tmp)
    boot = tmp / "bootstrap"
    sys.path[:0] = [str(boot / "targets/macos"), str(boot / "tests/targets")]
    tools, missing = oilbox(boot, tmp)
    scripts = checkout(boot, tmp, tools)
    scripts["missingDependencies"]["oilbox manifest"] = {"status": 1, "stderr": missing}
    scripts["oilbox"] = {n: r["build"] for n, r in tools.items()}
    sources = cross_tools(boot, tmp, tools)
    targets = {}
    for target, mode, runner in [(LINUX, "native", None), (ARM, "qemu-aarch64", emu["QEMU_AARCH64"]),
                                 (MAC, "darwin-adapter-qemu-aarch64", emu["QEMU_AARCH64"]),
                                 (WIN, "wine", emu["WINE"])]:
        host = Host(tmp, artifacts[target], mode, runner)
        if target != LINUX and not runner:
            if target != WIN:
                for image in (tmp / target).iterdir():
                    shutil.copyfile(image, host.work / image.name)
                    host.inspect(image.name)
            targets[target] = {"execution": "skipped", "images": host.images}
            print(f"{target} execution skipped, images inspected = {len(host.images)}")
            continue
        try:
            record = host.exercise(example, sources)
        finally:
            if target == WIN:
                server = Path(runner).with_name("wineserver")
                if server.exists():
                    run(server, "-w", env=host.wine_env)
        if target == LINUX and emu["QEMU_X86_64"]:
            replay = Host(tmp, artifacts[target], "qemu-x86_64", emu["QEMU_X86_64"])
            traced = replay.exercise(example, sources)
            assert record["commands"] == traced["commands"] and record["images"] == traced["images"]
            record["guestSyscalls"] = traced["guestSyscalls"]
        if target in (LINUX, ARM):
            record.update(loader=None, libraries=[], trace="QEMU user mode" if record["guestSyscalls"] else None)
        if target == MAC:
            record.update(loader="/usr/lib/dyld", libraries=["/usr/lib/libSystem.B.dylib"],
                          trace="Linux ARM64 adapter only")
        if target == WIN:
            record.update(libraries=sorted(record["images"]["oil.exe"]["imports"]), trace=None)
        record["download"] = artifacts[target]["filename"]
        record["oilboxTools"] = sorted(tools if target in (LINUX, ARM) else COMMON) if target != WIN else []
        record["checkoutOnly"] = ["suite"] if target != WIN else ["oindex.exe", "olint.exe"]
        record["requiredChildProcesses"] = []
        targets[target] = record
        print(f"{target} passed {len(host.commands)} probes ({mode}), inspected {len(host.images)} images")
    versions = {k: run(path, "--version", env=EMU).stdout.decode().splitlines()[0]
                for k, path in emu.items() if path}
    return {"schema": "oil.install-deps.v1", "tag": TAG, "revision": REVISION,
            "manifest": identity(tmp / "downloads/install.json"), "example": example,
            "onlineRecipeOnly": {
                "linux": ["sh", "mkdir", "curl", "sha256sum", "chmod"],
                "macos": ["sh", "mkdir", "curl", "shasum -a 256", "chmod"],
                "windows": ["PowerShell", "New-Item", "Invoke-WebRequest", "Get-FileHash", "Set-Content"]},
            "verificationHost": LINUX, "emulators": versions,
            "checkout": scripts, "targets": targets, "wasmNode": wasm(boot, tmp)}


def compare(report):
    recorded = json.loads((HERE / (TAG + ".json")).read_bytes())
    # Emulator versions are provenance. Compare observations for every available probe.
    assert report.keys() == recorded.keys() and report["targets"].keys() == recorded["targets"].keys()
    for key in report.keys() - {"emulators", "targets"}:
        assert recorded[key] == report[key], key
    for target, row in report["targets"].items():
        saved = recorded["targets"][target]
        if row["execution"] == "skipped":
            for name, image in row["images"].items():
                assert image == saved["images"][name], (target, name)
        else:
            if target == LINUX and not report["emulators"].get("QEMU_X86_64"):
                print("linux-x64 QEMU syscall replay skipped")
                saved["guestSyscalls"] = {}
                saved["trace"] = None
            assert row.keys() == saved.keys()
            for key in row:
                assert row[key] == saved[key], (target, key)


def render(value, depth=0):
    """Keep each argv, image receipt and syscall set together in the review diff."""
    if not isinstance(value, dict) or (len(value) <= 5 and
                                       all(not isinstance(v, dict) for v in value.values())):
        return json.dumps(value, sort_keys=True)
    pad = "  " * depth
    rows = [pad + "  " + json.dumps(k) + ": " + render(v, depth + 1) for k, v in sorted(value.items())]
    return "{\n" + ",\n".join(rows) + "\n" + pad + "}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="require both QEMU runners and Wine")
    parser.add_argument("--record", type=Path, metavar="NEW", help="save a complete replay to a fresh file")
    options = parser.parse_args()
    if options.record and options.record.exists():
        sys.exit(f"Report already exists at {options.record}")
    if not __debug__ or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        sys.exit("Use Linux x64 and Python without -O")
    with tempfile.TemporaryDirectory(prefix="oil-install-") as directory:
        report = audit(Path(directory).resolve(), options.full or options.record is not None)
    if options.record:
        with options.record.open("x") as stream:
            stream.write(render(report) + "\n")
    else:
        compare(report)
        print("Available checks matched the v0.2.0 installation evidence")
