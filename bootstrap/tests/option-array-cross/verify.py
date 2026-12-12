#!/usr/bin/env python3
"""Check native option arrays and oarray controls against independent traces."""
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
from cases import DROP, direct, hidden, programs, rejections, shared_errors

CODES = {DROP: "discarded-result", "missing effect": "effect", "unknown constant": "name",
         "possible division by zero": "range", "possible addition overflow": "range",
         "possible underflow": "range", "option array length must be 1..4": "range",
         "array index out of bounds": "range"}


def invoke(command, env=None, data=b""):
    return subprocess.run(command, input=data, capture_output=True, timeout=60, env=env)


def marked(source):
    before, after = ("// π\n" + source + "\nfn main()->unit{}\n").encode().split(b"@")
    return before + after, len(before)


def controls(tmp):
    lower = tmp / "oarray"
    subprocess.run([BOOT / "tools/oarray/build.sh", lower], check=True, timeout=60)
    samples = []
    for name, source, expected in programs():
        result = invoke([lower], data=source.encode())
        assert result.returncode == 0 and not result.stderr, (name, result)
        lowered = result.stdout
        assert b"record OarrayOpt" in lowered, name
        for op in (b"array_get(", b"array_set(", b"array_with("):
            assert op not in lowered, (name, op)
        samples.append((name, source.encode(), lowered, expected))
    count = 0
    for name, source, reason in shared_errors():
        data, byte = marked(source)
        result = invoke([lower], data=data)
        assert (result.returncode, result.stdout, result.stderr) == (
            2, b"", f"{reason} {byte}\n".encode()), (name, reason, byte, result)
        count += 1
    print(f"oarray: {len(samples)} controls, {count} rejections", flush=True)
    return samples


def build(work, tool, run, name, data, error=None, wide=False, owner=None):
    target = work.name
    linux, wasm, pe = target in LINUX.values(), target.startswith("wasm"), target == "pe"
    path = work / f"{name}.oil"
    path.write_bytes(data)
    paths = [path]
    if owner:
        paths.insert(0, work / "owner.oil")
        paths[0].write_bytes(owner)
    dest = path.with_suffix(".exe" if pe else ".bin")
    mapping = path.with_suffix(".map")
    status = 2 if error else 0
    issues, stderr = [], b""
    if error:
        reason, byte = error
        before = data[:byte]
        line, column = before.count(b"\n") + 1, byte - before.rfind(b"\n")
        code = "check" if pe else CODES.get(reason, "check")
        issues.append(dict(code=code, message=reason, file=str(path), line=line,
                           column=column, byte=byte, combinedByte=byte))
        if wasm:
            stderr = f"input 1:{line}:{column}: {reason} {byte}\n".encode()
        elif pe:
            stderr = f"{path}:{line}:{column}: {reason} at byte {byte}\n".encode()
        else:
            stderr = f"{reason} {byte}\n".encode()
    if wasm:
        args = ["--runtime"] if target == "wasm-runtime" else []
        if wide:
            args.append("--wide-results")
        args.append("--locations")
    else:
        flags = [] if pe else STRICT
        check = run([tool, "check", "--json", *flags, *paths])
        assert check.returncode == status and not check.stderr, (path, check)
        report = json.loads(check.stdout)
        assert report["schema"] == "oil.check.v1" and report["ok"] is (not error), report
        assert report["diagnostics"] == issues, (path, issues, report)
        args = ["build", *flags]
        if linux and error:
            args.extend(["--map", mapping])
    suffix = ["--target", target] if linux else []
    result = run([tool, *args, *paths, "-o", dest, *suffix])
    assert (result.returncode, result.stdout, result.stderr) == (status, b"", stderr), (path, stderr, result)
    if error:
        assert not dest.exists() and not mapping.exists(), path
        return
    assert dest.stat().st_size, dest
    if pe or target in ("macos", LINUX[platform.machine()]):
        assert report["imageBytes"] == dest.stat().st_size, (dest, report)
    return dest


def exercise(tmp, target, tool, run, execute, runtime, samples, controls_only):
    work = tmp / target
    work.mkdir()
    family = "wasm" if target.startswith("wasm") else "pe" if target == "pe" else "native"
    if target == "pe":
        check_pe = runpy.run_path(str(BOOT / "targets/windows/verify.py"))["check_pe"]

    def test(name, data, expected, owner=b""):
        image = build(work, tool, run, name, data, owner=owner)
        if target == "pe":
            check_pe(image.read_bytes(), False, helpers=(owner + data).count(b"fn ") - 1, extended=True)
        if execute:
            result = execute([image])
            assert result.returncode == 0 and not result.stderr, (image, result)
            if result.stdout != expected:
                got = result.stdout
                at = next((i for i, (a, b) in enumerate(zip(got, expected)) if a != b),
                          min(len(got), len(expected)))
                raise AssertionError(f"{image} at byte {at}: expected {expected[at:at+100]!r}, got {got[at:at+100]!r}")

    for name, _, lowered, expected in samples:
        test("control-" + name, lowered, expected)
    count = rejected = 0
    if not controls_only:
        for name, source, _, expected in samples:
            test(name, source, expected)
            count += 1
        for name, source, expected in direct(family == "native"):
            test(name, source.encode(), expected)
            count += 1
        owner, main, expected = hidden()
        test("hidden", main, expected, owner)
        count += 1
        for name, source, reason in rejections(family):
            data, byte = marked(source)
            build(work, tool, run, "bad-" + name, data, (reason, byte))
            rejected += 1
            if family == "wasm" and name.startswith("export-"):
                build(work, tool, run, "wide-" + name, data, (reason, byte), wide=True)
                rejected += 1
    action = f"executed via {runtime}" if execute else f"built only, missing {runtime}"
    print(f"{target}: {action}, {len(samples)} controls, {count} direct, {rejected} rejected builds", flush=True)
    return bool(execute)


def prefix(machine):
    if machine == platform.machine():
        return []
    key = "QEMU_" + machine.upper()
    qemu = os.getenv(key) or shutil.which("qemu-" + machine)
    return [qemu] if qemu else None


def macos(tmp, samples, controls_only):
    folder = tmp / "darwin"
    subprocess.run([MAC / "rebuild.sh", folder], timeout=60, check=True)
    sys.path.insert(0, str(MAC))
    from verify_shared import execute
    sys.path.pop(0)
    runner = prefix("aarch64")
    if runner is None:
        return exercise(tmp, "macos", folder / "oil-cross", invoke, None, "QEMU_AARCH64", samples, controls_only)

    def adapted(command):
        return execute(tmp, runner, command[0].read_bytes(), args=command[1:])

    return exercise(tmp, "macos", folder / "oil-macos", adapted, adapted, "Linux ARM64 adapter", samples, controls_only)


def windows(tmp, compiler, samples, controls_only):
    wine = os.getenv("WINE") or shutil.which("wine") or shutil.which("wine64")
    if not wine:
        return exercise(tmp, "pe", compiler, invoke, None, "Wine", samples, controls_only)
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
        return exercise(tmp, "pe", compiler, invoke, run, "Wine", samples, controls_only)
    finally:
        server = Path(shutil.which(wine) or wine).with_name("wineserver")
        if server.is_file():
            subprocess.run([server, "-w"], env=env, check=True, timeout=30)


def verify(tmp, selected, controls_only):
    samples = controls(tmp)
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
                yield exercise(tmp, target, native, invoke, None, "QEMU_" + machine.upper(), samples, controls_only)
            elif runner:
                tool = compile_tool(seed, tmp / ("oil-" + target), [BOOT / "oil.oil"], target)

                def emulated(command):
                    return invoke([*runner, *command])

                yield exercise(tmp, target, tool, emulated, emulated, "qemu-" + machine, samples, controls_only)
            else:
                yield exercise(tmp, target, native, invoke, invoke, "native Linux", samples, controls_only)
    if "macos" in selected:
        yield macos(tmp, samples, controls_only)

    def generator(folder, parts):
        sources = [BOOT / "targets" / folder / (part + ".oil") for part in parts.split()]
        return compile_tool(native, tmp / ("oil-" + folder), sources)

    if "wasm" in selected:
        wasm = generator("wasm", "source binary compile")

        def node(command):
            return invoke(["node", HERE.parent / "portable/run.mjs", *command])

        for mode in ("wasm", "wasm-runtime"):
            yield exercise(tmp, mode, wasm, invoke, node if shutil.which("node") else None, "Node", samples, controls_only)
    if "pe" in selected:
        yield windows(tmp, generator("windows", "source expressions statements pe x64 main"), samples, controls_only)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=FAMILIES, help="select one compiler family")
    parser.add_argument("--controls-only", action="store_true", help="run just the lowered baseline")
    parser.add_argument("--require-all", action="store_true", help="require all selected executions")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable Python assertions")
    if platform.system() != "Linux" or platform.machine() not in LINUX:
        parser.error("run on Linux x64 or ARM64")
    with tempfile.TemporaryDirectory(prefix="option-array-cross-") as directory:
        results = list(verify(Path(directory), [args.only] if args.only else FAMILIES, args.controls_only))
    if args.require_all and not all(results):
        raise SystemExit("incomplete coverage with --require-all")


if __name__ == "__main__":
    main()
