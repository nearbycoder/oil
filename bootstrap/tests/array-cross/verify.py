#!/usr/bin/env python3
"""Run shared fixed-array programs with Linux x64, Linux ARM64 and both Wasm modes."""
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
from cases import programs, rejections

STRICT = ["--must-use", "--strict-borrows"]
LINUX = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}
NODE = ["node", HERE.parent / "portable/run.mjs"]


def expect(command, status=0, stdout=b"", stderr=b""):
    result = subprocess.run(command, input=b"", capture_output=True, timeout=60)
    if (result.returncode != status or result.stderr != stderr or
            (stdout is not None and result.stdout != stdout)):
        raise AssertionError(f"expected exit {status}, stderr {stderr!r}, stdout {stdout!r}, got {result}")
    return result.stdout


def fixtures(tmp):
    good, bad = {}, {}
    for name, source, output in programs():
        path = tmp / f"{name}.oil"
        path.write_text(source)
        good[path] = output
    for name, marked, message, code in rejections():
        path = tmp / f"{name}.oil"
        before, after = ("// λ\n" + marked).encode().split(b"@")
        path.write_bytes(before + after + b"\nfn main()->unit{}\n")
        # The second subscript is diagnosed by the enclosing block on
        # Linux and by the projection itself on Wasm, at the same byte.
        native, wasm = message if isinstance(message, tuple) else (message, message)
        issue = dict(code=code, message=native, file=str(path), byte=len(before),
                     combinedByte=len(before), line=before.count(b"\n") + 1,
                     column=len(before) - before.rfind(b"\n"))
        bad[path] = issue, wasm
    return good, bad


def compilers(folder, host, runner):
    seed = BOOT / "seeds" / f"oil-{host}"
    native = [*runner, folder / "oil"]
    wasm = [*runner, folder / "oil-wasm"]
    expect([*runner, seed, "build", BOOT / "oil.oil", "-o", native[-1], "--target", host])
    sources = [BOOT / "targets/wasm" / f"{name}.oil" for name in ("source", "binary", "compile")]
    expect([*native, "build", *sources, "-o", wasm[-1], "--target", host])
    return native, wasm


def check(native, path, issue=None):
    data = expect([*native, "check", "--json", *STRICT, path], 2 if issue else 0, stdout=None)
    report = json.loads(data)
    if (report["schema"] != "oil.check.v1" or report["ok"] is not (issue is None)
            or report["diagnostics"] != ([issue] if issue else [])):
        raise AssertionError(f"{path}: expected {issue}, got {report}")


def compare(target, images):
    if images["update-literal"] != images["update-constants"]:
        raise AssertionError(f"{target}: constant update indexes changed code")
    for group in ("bound", "direct"):
        arrays = images[group + "-arrays"]
        if arrays != images[group + "-constants"]:
            raise AssertionError(f"{target}/{group}: constant widths or indexes changed code")
        # Wasm can project a computed array with select, while a computed
        # record may use a temporary. Both still have to pass the output test.
        if group == "bound" or target in LINUX.values():
            if arrays != images[group + "-records"]:
                raise AssertionError(f"{target}/{group}: different code for equivalent records")


def exercise(folder, target, builder, runner, good, bad, reference):
    work = folder / target
    work.mkdir()
    native = target in LINUX.values()
    suffix = ["--target", target] if native else []
    images = {}
    for source, output in good.items():
        dest = work / source.stem
        expect([*builder, source, "-o", dest, *suffix])
        data = dest.read_bytes()
        if not data or data != reference.setdefault((target, source.stem), data):
            raise AssertionError(f"{dest}: empty image or different bytes across hosts")
        images[source.stem] = data
        if runner is not None:
            expect([*runner, dest], stdout=output)
    compare(target, images)
    for source, (issue, wasm_message) in bad.items():
        dest = work / source.stem
        mapping = dest.with_suffix(".map")
        if native:
            flags = ["--map", mapping]
            reason = issue["message"]
        else:
            flags = ["--locations"]
            reason = f"input 1:{issue['line']}:{issue['column']}: {wasm_message}"
        error = f"{reason} {issue['byte']}\n".encode()
        expect([*builder, *flags, source, "-o", dest, *suffix], 2, stderr=error)
        if dest.exists() or mapping.exists():
            raise AssertionError(f"{dest}: rejected build left output")
    action = "executed" if runner is not None else "built only"
    print(f"{folder.name} -> {target}: {len(good)} {action}, {len(bad)} rejected", flush=True)


def verify(tmp, hosts):
    good, bad = fixtures(tmp)
    reference = {}
    for host, runner in hosts.items():
        folder = tmp / host
        folder.mkdir()
        native, wasm = compilers(folder, host, runner)
        for source in good:
            check(native, source)
        for source, (issue, _) in bad.items():
            check(native, source, issue)
        for target in LINUX.values():
            exercise(folder, target, [*native, "build", *STRICT], hosts.get(target), good, bad, reference)
        exercise(folder, "wasm", wasm, NODE, good, bad, reference)
        exercise(folder, "wasm-runtime", [*wasm, "--runtime"], NODE, good, bad, reference)
    if len(hosts) == 2:
        print(f"Both compiler hosts emitted identical bytes for all {len(reference)} images")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-all", action="store_true", help="fail unless both Linux CPUs can run")
    args = parser.parse_args()
    cpu = platform.machine()
    if platform.system() != "Linux" or cpu not in LINUX:
        parser.error("run on Linux x64 or ARM64")
    if not shutil.which("node"):
        parser.error("Node is required for Wasm execution")
    hosts = {LINUX[cpu]: []}
    other = "aarch64" if cpu == "x86_64" else "x86_64"
    key = "QEMU_" + other.upper()
    qemu = os.getenv(key) or shutil.which("qemu-" + other)
    if qemu:
        hosts[LINUX[other]] = [qemu]
    elif args.require_all:
        parser.error(f"set {key} for {LINUX[other]} execution")
    else:
        print(f"SKIP {LINUX[other]} compiler host and execution (set {key})")
    with tempfile.TemporaryDirectory(prefix="array-cross-") as tmp:
        verify(Path(tmp), hosts)


if __name__ == "__main__":
    main()
