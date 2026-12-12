#!/usr/bin/env python3
"""Check optional successes and one-field record controls across bootstrap targets."""
import argparse
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
MAC = BOOT / "targets/macos"
LINUX = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}
FAMILIES = ("linux", "macos", "wasm", "pe")
STRICT = ["--must-use", "--strict-borrows"]
sys.path.insert(0, str(HERE))
from cases import DROP, programs, rejections, unwrap


def invoke(command, env=None):
    return subprocess.run(command, input=b"", capture_output=True, timeout=60, env=env)


def build(work, tool, run, name, source, reason=None, wide=False):
    target = work.name
    linux = target in LINUX.values()
    wasm = target.startswith("wasm")
    pe = target == "pe"
    path = work / f"{name}.oil"
    dest = path.with_suffix(".exe" if pe else ".bin")
    status = 2 if reason else 0
    error = b""
    if reason:
        before, after = source.split("@")
        source = before + after
        prefix = before.encode()
        byte = len(prefix)
        line, column = prefix.count(b"\n") + 1, byte - prefix.rfind(b"\n")
        if wasm:
            error = f"input 1:{line}:{column}: {reason} {byte}\n".encode()
        elif pe:
            error = f"{path}:{line}:{column}: {reason} at byte {byte}\n".encode()
        else:
            error = f"{reason} {byte}\n".encode()
    path.write_bytes(source.encode())
    if wasm:
        args = ["--runtime"] if target == "wasm-runtime" else []
        if wide:
            args.append("--wide-results")
        args.append("--locations")
    else:
        flags = [] if pe else STRICT
        check = run([tool, "check", "--json", *flags, path])
        assert check.returncode == status and not check.stderr, check
        report = json.loads(check.stdout)
        assert report["schema"] == "oil.check.v1" and report["ok"] is (not reason), report
        issues = []
        if reason:
            code = "check"
            if not pe and reason == "missing effect":
                code = "effect"
            if reason == DROP:
                code = "discarded-result"
            issues.append(dict(code=code, message=reason, file=str(path), line=line,
                               column=column, byte=byte, combinedByte=byte))
        assert report["diagnostics"] == issues, (issues, report)
        args = ["build", *flags]
    suffix = ["--target", target] if linux else []
    result = run([tool, *args, path, "-o", dest, *suffix])
    assert (result.returncode, result.stdout, result.stderr) == (status, b"", error), (error, result)
    if reason:
        assert not dest.exists(), f"rejection left {dest}"
        return
    assert dest.stat().st_size, dest
    if pe or target in ("macos", LINUX[platform.machine()]):
        assert report["imageBytes"] == dest.stat().st_size, (dest, report)
    return dest


def exercise(tmp, target, tool, run, execute, runtime, controls_only):
    work = tmp / target
    work.mkdir()
    if target == "pe":
        check_pe = runpy.run_path(str(BOOT / "targets/windows/verify.py"))["check_pe"]

    def test(name, source, expected):
        image = build(work, tool, run, name, source)
        if target == "pe":
            check_pe(image.read_bytes(), False, helpers=source.count("fn ") - 1, extended=True)
        if execute:
            result = execute([image])
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), (image, expected, result)
        return image

    controls = rejected = 0
    direct = {}
    for name, control, expected in programs():
        reference = test(name + "-control", control, expected)
        controls += 1
        if controls_only:
            continue
        source = unwrap(control)
        image = test(name, source, expected)
        if target.startswith("wasm"):
            assert image.read_bytes() == reference.read_bytes(), f"{target}/{name}: different module"
        direct[name] = source
    if not controls_only:
        family = "wasm" if target.startswith("wasm") else "pe" if target == "pe" else "native"
        for name, source, reason in rejections(family, direct):
            build(work, tool, run, "bad-" + name, source, reason)
            rejected += 1
            if family == "wasm" and name.startswith("export-"):
                build(work, tool, run, "wide-" + name, source, reason, wide=True)
                rejected += 1
    action = f"executed via {runtime}" if execute else f"built only, missing {runtime}"
    print(f"{target}: {action}, {controls} controls, {len(direct)} direct, {rejected} rejected builds", flush=True)
    return bool(execute)


def prefix(machine):
    if machine == platform.machine():
        return []
    key = "QEMU_" + machine.upper()
    qemu = os.getenv(key) or shutil.which("qemu-" + machine)
    return [qemu] if qemu else None


def macos(tmp, controls_only):
    folder = tmp / "darwin"
    subprocess.run([MAC / "rebuild.sh", folder], timeout=60, check=True)
    sys.path.insert(0, str(MAC))
    from verify_shared import execute
    sys.path.pop(0)
    runner = prefix("aarch64")
    if runner is None:
        return exercise(tmp, "macos", folder / "oil-cross", invoke, None, "QEMU_AARCH64", controls_only)

    def adapted(command):
        return execute(tmp, runner, command[0].read_bytes(), args=command[1:])

    return exercise(tmp, "macos", folder / "oil-macos", adapted, adapted, "Linux ARM64 adapter", controls_only)


def windows(tmp, compiler, controls_only):
    wine = os.getenv("WINE") or shutil.which("wine") or shutil.which("wine64")
    if not wine:
        return exercise(tmp, "pe", compiler, invoke, None, "Wine", controls_only)
    env = dict(os.environ, WINEPREFIX=str(tmp / "prefix"), WINEDEBUG="-all",
               WINEDLLOVERRIDES="winemenubuilder.exe=d;mscoree,mshtml=")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)

    def run(command):
        result = invoke([wine, *command], env)
        result.stderr = result.stderr.removeprefix(b"ntsync: up and running.\n")
        return result

    try:
        # Keep prefix initialization messages separate from the test programs.
        run(["cmd.exe", "/c", "exit", "0"]).check_returncode()
        return exercise(tmp, "pe", compiler, invoke, run, "Wine", controls_only)
    finally:
        server = Path(shutil.which(wine) or wine).with_name("wineserver")
        if server.is_file():
            subprocess.run([server, "-w"], env=env, check=True, timeout=30)


def verify(tmp, selected, controls_only):
    host = LINUX[platform.machine()]
    native = tmp / ("oil-" + host)

    def compile_tool(compiler, output, sources, target=host):
        subprocess.run([compiler, "build", *sources, "-o", output, "--target", target],
                       check=True, timeout=60)
        return output

    seed = BOOT / "seeds" / ("oil-" + host)
    if any(family != "macos" for family in selected):
        compile_tool(seed, native, [BOOT / "oil.oil"])
    if "linux" in selected:
        for machine, target in LINUX.items():
            runner = prefix(machine)
            if runner is None:
                yield exercise(tmp, target, native, invoke, None, "QEMU_" + machine.upper(), controls_only)
            elif runner:
                tool = compile_tool(seed, tmp / ("oil-" + target), [BOOT / "oil.oil"], target)

                def emulated(command):
                    return invoke([*runner, *command])

                yield exercise(tmp, target, tool, emulated, emulated, "qemu-" + machine, controls_only)
            else:
                yield exercise(tmp, target, native, invoke, invoke, "native Linux", controls_only)
    if "macos" in selected:
        yield macos(tmp, controls_only)

    def generator(folder, parts):
        sources = [BOOT / "targets" / folder / (part + ".oil") for part in parts.split()]
        return compile_tool(native, tmp / ("oil-" + folder), sources)

    if "wasm" in selected:
        wasm = generator("wasm", "source binary compile")

        def node(command):
            return invoke(["node", HERE.parent / "portable/run.mjs", *command])

        for mode in ("wasm", "wasm-runtime"):
            yield exercise(tmp, mode, wasm, invoke, node if shutil.which("node") else None, "Node", controls_only)
    if "pe" in selected:
        yield windows(tmp, generator("windows", "source expressions statements pe x64 main"), controls_only)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=FAMILIES, help="select one compiler family")
    parser.add_argument("--controls-only", action="store_true", help="run just the record baseline")
    parser.add_argument("--require-all", action="store_true", help="require all selected executions")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable Python assertions")
    if platform.system() != "Linux" or platform.machine() not in LINUX:
        parser.error("run on Linux x64 or ARM64")
    with tempfile.TemporaryDirectory(prefix="result-option-cross-") as directory:
        results = list(verify(Path(directory), [args.only] if args.only else FAMILIES, args.controls_only))
    if args.require_all and not all(results):
        raise SystemExit("incomplete coverage with --require-all")


if __name__ == "__main__":
    main()
