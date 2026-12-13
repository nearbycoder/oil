"""Build the shipping compilers in separate source trees and run their images."""
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
import sys

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
ROOT = BOOT.parent
HOST = runpy.run_path(str(BOOT / "agent/capabilities/verify.py"))
LINUX, run, digest = HOST["LINUX"], HOST["run"], HOST["digest"]
TARGETS = (*LINUX.values(), "macos-arm64", "windows-x64", "wasm", "wasm-runtime")


def release_tree(work, matrix):
    """Extract only named inputs at the pinned commit, without touching the checkout."""
    revision = matrix["baselineCommit"]
    tag = matrix["baseline"]
    actual = run(["git", "rev-parse", f"refs/tags/{tag}^{{commit}}"], ROOT).stdout.decode().strip()
    if tag != "v0.2.0" or actual != revision:
        raise ValueError(f"Expected {tag} at {revision}, found {actual}")
    root = work / "release"
    root.mkdir()
    archive = run(["git", "archive", "--format=tar", revision, "docs/releases/v0.2.0.md",
                   "bootstrap/seeds", "bootstrap/oil.oil", "bootstrap/targets/macos",
                   "bootstrap/targets/wasm", "bootstrap/targets/windows",
                   "bootstrap/tests/portable"], ROOT)
    run(["tar", "-xf", "-"], root, data=archive.stdout)
    return root / "bootstrap"


def verify_compilers(boot):
    """Validate every seed before running it. Return the tagged PE hash and size."""
    seeds = [boot / "seeds" / ("oil-" + target) for target in (*LINUX.values(), "macos-arm64")]
    if boot == BOOT:
        sums = {boot / name: sha for sha, name in
                (line.split() for line in (boot / "SHA256SUMS").read_text().splitlines())}
        for seed in seeds:
            if digest(seed.read_bytes()) != sums[seed]:
                raise ValueError(f"Seed differs from SHA256SUMS: {seed.name}")
        return None
    release = (boot.parent / "docs/releases/v0.2.0.md").read_text()
    hashes = {name: (int(size), sha) for name, size, sha in re.findall(
        r"`(oil-[\w.-]+)` \| (\d+) \| `([a-f0-9]{64})`", release)}
    for seed in seeds:
        if (seed.stat().st_size, digest(seed.read_bytes())) != hashes[seed.name]:
            raise ValueError(f"Invalid release seed: {seed.name}")
    return hashes["oil-windows-x64.exe"]


def linux_runner(machine):
    if machine == platform.machine():
        return []
    qemu = os.environ.get("QEMU_" + machine.upper()) or shutil.which("qemu-" + machine)
    return [qemu] if qemu else None


def commands(tool, prefix, env=None):
    def compile_source(args):
        return run([*prefix, tool, *args], Path.cwd(), env=env, statuses=(0, 2), timeout=90)

    def execute(path, data):
        return run([*prefix, path], Path.cwd(), data=data, env=env, timeout=90)

    return compile_source, execute


def compilers(boot, work):
    """Yield target, compiler, execution mode, compiler invocation and program invocation."""
    pe_hash = verify_compilers(boot)
    host = LINUX[platform.machine()]
    seed = boot / "seeds" / ("oil-" + host)

    def build(tool, output, inputs):
        run([tool, "build", *inputs, "-o", output], work)
        return output

    for machine, target in LINUX.items():
        runner = linux_runner(machine)
        tool = boot / "seeds" / ("oil-" + target) if runner is not None else seed
        compile_source, execute = commands(tool, runner or [])
        mode = "cross-build" if runner is None else "qemu" if runner else "native"
        yield target, tool, mode, compile_source, execute if runner is not None else None

    # The adapter checks the signature, then runs the original ARM64 code
    # with a Linux entry point and Darwin syscall translations.
    runner = linux_runner("aarch64")
    if runner is None:
        run([boot / "targets/macos/rebuild.sh", work / "darwin"], work,
            env=dict(os.environ, OIL_SEED=str(seed)))
        mac = work / "darwin/oil-cross"
        yield "macos-arm64", mac, "cross-build", commands(mac, [])[0], None
    else:
        sys.path.insert(0, str(BOOT / "targets/macos"))
        from verify_shared import execute as adapted
        sys.path.pop(0)
        mac = boot / "seeds/oil-macos-arm64"

        def check_mac(args):
            return adapted(work, runner, mac.read_bytes(), args=args)

        def run_mac(path, data):
            return adapted(work, runner, path.read_bytes(), data=data)

        mode = "darwin-adapter" + ("+qemu" if runner else "")
        yield "macos-arm64", mac, mode, check_mac, run_mac

    def generator(name, parts):
        sources = [boot / "targets" / name / (part + ".oil") for part in parts.split()]
        return build(seed, work / ("oil-" + name), sources), sources

    wasm, _ = generator("wasm", "source binary compile")

    def node(path, data):
        return run(["node", boot / "tests/portable/run.mjs", path], Path.cwd(), data=data)

    execute = node if shutil.which("node") else None
    for target in ("wasm", "wasm-runtime"):
        yield target, wasm, "node" if execute else "build-only", commands(wasm, [])[0], execute

    cross, sources = generator("windows", "source expressions statements pe x64 main")
    pe = build(cross, work / "oil.exe", sources)
    if pe_hash and (pe.stat().st_size, digest(pe.read_bytes())) != pe_hash:
        raise ValueError("Incorrect v0.2.0 PE compiler")
    wine = os.environ.get("WINE") or shutil.which("wine") or shutil.which("wine64")
    if not wine:
        yield "windows-x64", cross, "cross-build", commands(cross, [])[0], None
        return
    prefix = work / "prefix"
    env = dict(os.environ, WINE=wine, WINEPREFIX=str(prefix), WINEDEBUG="-all",
               WINEDLLOVERRIDES="winemenubuilder.exe=d;mscoree,mshtml=")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    try:
        HOST["start_wine_server"](work, env)
        run([wine, "cmd.exe", "/c", "exit", "0"], work, env=env, timeout=90)
        yield "windows-x64", pe, "wine", *commands(pe, [wine], env)
    finally:
        if prefix.exists():
            server = Path(shutil.which(wine) or wine).with_name("wineserver")
            if server.is_file():
                run([server, "-w"], work, env=env)
