#!/usr/bin/env python3
"""Check guarded unsigned differences on Linux, Wasm and Windows x64."""
import argparse
import os
import platform
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from cases import UNDERFLOW, cases

PE = runpy.run_path(str(BOOT / "targets/windows/verify.py"))


def invoke(command, env=None):
    return subprocess.run(command, input=b"", capture_output=True, timeout=60, env=env)


def diagnostic(source, case, backend):
    error = case.errors[backend]
    message, mark = error if isinstance(error, tuple) else (error, "@")
    assert case.source.count(mark) == 1, case.name
    before = case.source.split(mark)[0].replace("@", "").replace("~", "").encode()
    if backend == "pe":
        return PE["expected_diagnostic"](source, before, message)
    if backend in ("wasm", "wasm-runtime") and message == UNDERFLOW:
        message = "possible subtraction underflow"
    return f"{message} {len(before)}\n".encode()


def exercise(folder, target, compiler, runner, images, env=None):
    work = folder / target
    work.mkdir()
    backend = "native" if target.startswith("linux-") else target
    suffix = ["--target", target] if backend == "native" else []
    build = [*compiler, "build"] if backend in ("native", "pe") else compiler
    built = rejected = 0
    for case in cases():
        source = work / (case.name + ".oil")
        source.write_text(case.source.replace("@", "").replace("~", ""))
        image = source.with_suffix(".exe" if backend == "pe" else ".bin")
        label = f"{folder.name}/{target}/{case.name}"
        expected = diagnostic(source, case, backend) if backend in case.errors else b""
        status = 2 if expected else 0
        # Native check runs once on the host. Both Linux builds must agree.
        if target == folder.name or backend == "pe":
            check = invoke([*compiler, "check", source])
            if (check.returncode, check.stdout, check.stderr) != (status, b"", expected):
                raise AssertionError(f"{label}: check expected {expected!r}, got {check}\n{case.source}")
        result = invoke([*build, source, "-o", image, *suffix])
        if (result.returncode, result.stdout, result.stderr) != (status, b"", expected):
            raise AssertionError(f"{label}: build expected {expected!r}, got {result}\n{case.source}")
        if expected:
            if image.exists():
                raise AssertionError(f"{label}: rejected build left an image")
            rejected += 1
            continue
        data = image.read_bytes()
        if not data or images.setdefault((target, case.name), data) != data:
            raise AssertionError(f"{label}: empty image or host-dependent bytes")
        if backend == "pe":
            PE["check_pe"](data, False, helpers=case.source.count("fn ") - 1,
                           extended="record " in case.source or "enum " in case.source)
        built += 1
        if runner is not None:
            result = invoke([*runner, image], env)
            # Wine may report prefix initialization on its own stderr.
            if result.returncode or result.stdout != case.output or (result.stderr and backend != "pe"):
                raise AssertionError(f"{label}: expected {case.output!r}, got {result}")
    action = "executed" if runner is not None else "built"
    print(f"{folder.name} -> {target}: {built} {action}, {rejected} rejected", flush=True)


def build_compilers(folder, host, runner):
    def build(compiler, name, sources):
        path = folder / name
        subprocess.run([*runner, compiler, "build", *sources, "-o", path], check=True, timeout=60)
        return path

    native = build(BOOT / "seeds" / f"oil-{host}", "oil", [BOOT / "oil.oil"])

    def generator(target, names):
        sources = [BOOT / "targets" / target / f"{name}.oil" for name in names.split()]
        return build(native, target + "-compiler", sources)

    wasm = generator("wasm", "source binary compile")
    pe = generator("windows", "source expressions statements pe x64 main")
    return [*runner, native], [*runner, wasm], [*runner, pe]


def verify(tmp, hosts, wine, env):
    images = {}
    for host, runner in hosts.items():
        folder = tmp / host
        folder.mkdir()
        native, wasm, pe = build_compilers(folder, host, runner)
        for target in ("linux-x64", "linux-arm64"):
            exercise(folder, target, native, runner if target == host else None, images)
        node = ["node", HERE.parent / "portable/run.mjs"]
        exercise(folder, "wasm", wasm, node, images)
        exercise(folder, "wasm-runtime", [*wasm, "--runtime"], node, images)
        exercise(folder, "pe", pe, [wine] if wine else None, images, env)
    if len(hosts) == 2:
        print(f"Both Linux hosts emitted identical bytes for all {len(images)} images")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-all", action="store_true", help="require QEMU and Wine")
    args = parser.parse_args()
    cpu = platform.machine()
    if platform.system() != "Linux" or cpu not in ("x86_64", "aarch64"):
        parser.error("run on Linux x64 or ARM64")
    if not shutil.which("node"):
        parser.error("Node is required to run Wasm")
    targets = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}
    hosts = {targets[cpu]: []}
    other = "aarch64" if cpu == "x86_64" else "x86_64"
    qemu = os.getenv("QEMU_" + other.upper()) or shutil.which("qemu-" + other)
    if qemu:
        hosts[targets[other]] = [qemu]
    else:
        print(f"SKIP {targets[other]} host and execution (no QEMU)")
    wine = os.getenv("WINE") or shutil.which("wine")
    if not wine:
        print("SKIP Windows x64 execution (no Wine), checking PE structure and diagnostics")
    if args.require_all and not (wine and qemu):
        parser.error("--require-all needs both Wine and QEMU")

    with tempfile.TemporaryDirectory(prefix="ordered-cross-") as temp:
        tmp = Path(temp)
        env = dict(os.environ, WINEPREFIX=str(tmp / "wine"), WINEDEBUG="-all",
                   WINEDLLOVERRIDES="winemenubuilder.exe=d;mscoree,mshtml=")
        env.pop("DISPLAY", None)
        env.pop("WAYLAND_DISPLAY", None)
        try:
            verify(tmp, hosts, wine, env)
        finally:
            if wine and shutil.which(wine):
                server = Path(shutil.which(wine)).with_name("wineserver")
                if server.is_file():
                    subprocess.run([server, "-w"], env=env, check=True, timeout=30)


if __name__ == "__main__":
    main()
