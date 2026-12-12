#!/usr/bin/env python3
"""Compare checked array updates, oarray lowering and independent output on Linux, Wasm and PE."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from cases import DROP, direct, operation_errors, rejections, shared

STRICT = ["--must-use", "--strict-borrows"]
LINUX = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}
SOURCES = {"wasm": "source binary compile", "windows": "source expressions statements pe x64 main"}
CODES = {DROP: "discarded-result", "missing effect": "effect",
         "possible division by zero": "range", "possible addition overflow": "range"}


def expect(command, status=0, *, data=b"", stdout=b"", stderr=b"", wine_env=None):
    result = subprocess.run(command, input=data, capture_output=True, timeout=60, env=wine_env)
    error = result.stderr
    if wine_env:
        error = error.removeprefix(b"ntsync: up and running.\n")
    if result.returncode != status or error != stderr:
        raise AssertionError(f"{command}: expected exit {status} and {stderr!r}, "
                             f"got {result.returncode}, {error!r}, {result.stdout[:300]!r}")
    if stdout is not None and result.stdout != stdout:
        offset = next((i for i, (a, b) in enumerate(zip(stdout, result.stdout)) if a != b),
                      min(len(stdout), len(result.stdout)))
        raise AssertionError(f"{command}: at byte {offset}, expected {stdout[offset:offset+100]!r}, "
                             f"got {result.stdout[offset:offset+100]!r}")
    return result.stdout


def marked(source):
    before, after = ("// λ\n" + source).encode().split(b"@")
    return before + after + b"fn main()->unit{}\n", len(before)


def controls(tmp):
    tool = tmp / "oarray"
    expect([BOOT / "tools/oarray/build.sh", tool])
    good = {}
    for name, source, expected in shared():
        original = source.encode()
        lowered = expect([tool], data=original, stdout=None)
        if b"array_set(" in lowered or b"fn OarraySetU" not in lowered:
            raise AssertionError(f"{name}: missing or incomplete lowering")
        good[name] = original, expected
        good["lower-" + name] = lowered, expected
    count = 0
    for name, source, message in operation_errors():
        data, byte = marked(source)
        expect([tool], 2, data=data, stderr=f"{message} {byte}\n".encode())
        count += 1
    print(f"oarray: {len(good) // 2} controls, {count} rejections", flush=True)
    return good


def check(compiler, flags, paths, issue=None):
    raw = expect([compiler, "check", "--json", *flags, *paths], 2 if issue else 0, stdout=None)
    report = json.loads(raw)
    if (report["schema"] != "oil.check.v1" or report["ok"] is not (issue is None)
            or report["diagnostics"] != ([issue] if issue else [])):
        raise AssertionError(f"{paths}: expected {issue}, got {report}")


def exercise(tmp, label, compiler, runner, good, *, seed=None, wine_env=None):
    if label in LINUX.values():
        kind, flags = "linux", ["build", *STRICT]
    elif label == "pe":
        kind, flags = "pe", ["build"]
    else:
        kind, flags = "wasm", ["--runtime"] if label == "wasm-runtime" else []
    linux, pe = kind == "linux", kind == "pe"
    check_flags = STRICT if linux else []
    work = tmp / label
    work.mkdir()
    suffix = ["--target", label] if linux else []
    # Supply the private helper as a separate input in every compiler.
    owner = work / "owner.oil"
    owner.write_text("private fn array_set()->u64{0}fn other()->u64{array_set()}")
    programs = good.copy()
    for name, source, output in direct(linux):
        programs[name] = source.encode(), output
    for name, (data, expected) in programs.items():
        path = work / f"{name}.oil"
        path.write_bytes(data)
        sources = [owner, path] if name == "hidden" else [path]
        dest = work / (name + (".exe" if pe else ""))
        tool = seed if linux and name.startswith("lower-") else compiler
        if linux or pe:
            check(tool, check_flags, sources)
        expect([tool, *flags, *sources, "-o", dest, *suffix])
        if not dest.stat().st_size:
            raise AssertionError(f"{dest}: empty image")
        if runner is not None:
            expect([*runner, dest], stdout=expected, wine_env=wine_env)

    count = 0
    for name, source, message in rejections(kind):
        data, byte = marked(source)
        path = work / f"bad-{name}.oil"
        path.write_bytes(data)
        dest = work / f"bad-{name}"
        mapping = dest.with_suffix(".map")
        line = data[:byte].count(b"\n") + 1
        column = byte - data[:byte].rfind(b"\n")
        if linux or pe:
            issue = dict(code="check" if pe else CODES.get(message, "check"), message=message,
                         file=str(path), byte=byte, combinedByte=byte, line=line, column=column)
            check(compiler, check_flags, [path], issue)
        if linux:
            options, error = ["--map", mapping], f"{message} {byte}\n"
        elif pe:
            options, error = [], f"{path}:{line}:{column}: {message} at byte {byte}\n"
        else:
            options, error = ["--locations"], f"input 1:{line}:{column}: {message} {byte}\n"
        modes = [(options, dest)]
        if kind == "wasm" and name.startswith("export-"):
            modes.append((["--wide-results", *options], dest.with_suffix(".wide")))
        for mode, output in modes:
            expect([compiler, *flags, *mode, path, "-o", output, *suffix], 2, stderr=error.encode())
            if output.exists() or mapping.exists():
                raise AssertionError(f"{path}: rejected build left output")
            count += 1
    action = "executed" if runner is not None else "built only"
    print(f"{label}: {len(programs)} {action}, {count} rejected builds", flush=True)


def verify(tmp, selected, require_all):
    cpu = platform.machine()
    host = LINUX[cpu]
    seed = BOOT / "seeds" / f"oil-{host}"
    native = tmp / "oil"
    expect([seed, "build", BOOT / "oil.oil", "-o", native, "--target", host])
    good = controls(tmp)
    if "linux" in selected:
        for machine, target in LINUX.items():
            key = "QEMU_" + machine.upper()
            emulator = os.getenv(key) or shutil.which("qemu-" + machine)
            if cpu != machine and not emulator and require_all:
                raise SystemExit(f"Set {key} for {target} execution")
            runner = [] if cpu == machine else [emulator] if emulator else None
            exercise(tmp, target, native, runner, good, seed=seed)
    for kind, folder in (("wasm", "wasm"), ("pe", "windows")):
        if kind not in selected:
            continue
        tool = tmp / ("oil-" + kind)
        sources = [BOOT / "targets" / folder / f"{part}.oil" for part in SOURCES[folder].split()]
        expect([native, "build", *sources, "-o", tool, "--target", host])
        if kind == "wasm":
            for label in ("wasm", "wasm-runtime"):
                exercise(tmp, label, tool, ["node", HERE.parent / "portable/run.mjs"], good)
        else:
            wine = os.getenv("WINE") or shutil.which("wine")
            if not wine and require_all:
                raise SystemExit("Set WINE for PE execution")
            prefix = tmp / "wine"
            prefix.mkdir()
            env = dict(os.environ, WINEPREFIX=str(prefix), WINEDEBUG="-all",
                       WINEDLLOVERRIDES="winemenubuilder.exe,mscoree,mshtml=d")
            try:
                exercise(tmp, kind, tool, [wine] if wine else None, good, wine_env=env)
            finally:
                if wine:
                    server = Path(shutil.which(wine) or wine).with_name("wineserver")
                    if server.exists():
                        expect([server, "-w"], wine_env=env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=["linux", "wasm", "pe"], help="test one compiler family")
    parser.add_argument("--require-all", action="store_true", help="require execution of all selected targets")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() not in LINUX:
        parser.error("run on Linux x64 or ARM64")
    with tempfile.TemporaryDirectory(prefix="array-set-") as folder:
        verify(Path(folder), [args.only] if args.only else ["linux", "wasm", "pe"], args.require_all)


if __name__ == "__main__":
    main()
