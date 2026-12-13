#!/usr/bin/env python3
"""Check route values, copies and diagnostics across bootstrap targets."""
import argparse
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
sys.path.insert(0, str(HERE))
from routes import programs, rejections

# Use the option array suite's check/build contract, including exact JSON
# reports, diagnostic locations, image sizes and absence of rejected maps.
cross = runpy.run_path(str(HERE.parent / "option-array-cross/verify.py"))
cross["CODES"]["array length must be 1..8"] = "range"
build, invoke, prefix = (cross[key] for key in ("build", "invoke", "prefix"))
LINUX = cross["LINUX"]


def exercise(tmp, target, compiler, run, execute, runtime, controls_only):
    work = tmp / target
    work.mkdir()
    if target == "pe":
        check_pe = runpy.run_path(str(BOOT / "targets/windows/verify.py"))["check_pe"]

    def test(name, source, expected):
        owner, _, main = source.encode().rpartition(b"// consumer\n")
        image = build(work, compiler, run, name, main, owner=owner)
        if target == "pe":
            # The v0.2 verifier predates the 16-word value area.
            frame = {"value_words": 16} if name in ("layouts", "words") else {}
            check_pe(image.read_bytes(), False, helpers=source.count("fn ") - 1, extended=True, **frame)
        if execute:
            result = execute([image])
            assert result.returncode == 0 and not result.stderr, (image, result)
            got = result.stdout
            if got != expected:
                at = next((i for i, (x, y) in enumerate(zip(got, expected)) if x != y),
                          min(len(got), len(expected)))
                raise AssertionError(f"{image} at byte {at}: expected {expected[at:at+100]!r}, got {got[at:at+100]!r}")

    controls = direct = rejected = 0
    for name, source, control, expected in programs():
        if control:
            test("control-" + name, control, expected)
            controls += 1
        if not controls_only:
            test(name, source, expected)
            direct += 1
    if not controls_only:
        family = "wasm" if target.startswith("wasm") else "pe" if target == "pe" else "native"
        for name, source, message in rejections(family):
            data, byte = cross["marked"](source)
            build(work, compiler, run, "bad-" + name, data, (message, byte))
            rejected += 1
            if family == "wasm" and name.startswith("export-"):
                build(work, compiler, run, "wide-" + name, data, (message, byte), wide=True)
                rejected += 1
    action = f"executed via {runtime}" if execute else f"built only, missing {runtime}"
    print(f"{target}: {action}, {controls} controls, {direct} direct, {rejected} rejected builds", flush=True)
    return bool(execute)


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
        run(["cmd.exe", "/c", "exit", "0"]).check_returncode()
        return exercise(tmp, "pe", compiler, invoke, run, "Wine", controls_only)
    finally:
        server = Path(shutil.which(wine) or wine).with_name("wineserver")
        if server.is_file():
            subprocess.run([server, "-w"], env=env, check=True, timeout=30)


def verify(tmp, selected, controls_only):
    host = LINUX[platform.machine()]
    seed = BOOT / "seeds" / ("oil-" + host)

    def compile_tool(compiler, name, sources, target=host):
        output = tmp / ("oil-" + name)
        subprocess.run([compiler, "build", *sources, "-o", output, "--target", target],
                       check=True, timeout=60)
        return output

    if any(family != "macos" for family in selected):
        native = compile_tool(seed, host, [BOOT / "oil.oil"])
    if "linux" in selected:
        for machine, target in LINUX.items():
            runner = prefix(machine)
            if runner is None:
                yield exercise(tmp, target, native, invoke, None, "QEMU_" + machine.upper(), controls_only)
            elif runner:
                tool = compile_tool(seed, target, [BOOT / "oil.oil"], target)

                def emulated(command):
                    return invoke([*runner, *command])

                yield exercise(tmp, target, tool, emulated, emulated, "qemu-" + machine, controls_only)
            else:
                yield exercise(tmp, target, native, invoke, invoke, "native Linux", controls_only)
    if "macos" in selected:
        folder = tmp / "darwin"
        subprocess.run([MAC / "rebuild.sh", folder], timeout=60, check=True)
        runner = prefix("aarch64")
        if runner is None:
            yield exercise(tmp, "macos", folder / "oil-cross", invoke, None, "QEMU_AARCH64", controls_only)
        else:
            sys.path.insert(0, str(MAC))
            from verify_shared import execute

            def adapted(command):
                return execute(tmp, runner, command[0].read_bytes(), args=command[1:])

            yield exercise(tmp, "macos", folder / "oil-macos", adapted, adapted,
                           "Linux ARM64 adapter", controls_only)

    def generator(folder, parts):
        sources = [BOOT / "targets" / folder / (part + ".oil") for part in parts.split()]
        return compile_tool(native, folder, sources)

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
    parser.add_argument("--only", choices=cross["FAMILIES"], help="select one compiler family")
    parser.add_argument("--controls-only", action="store_true", help="run just the v0.2 controls")
    parser.add_argument("--require-all", action="store_true", help="require all selected executions")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable Python assertions")
    if platform.system() != "Linux" or platform.machine() not in LINUX:
        parser.error("run on Linux x64 or ARM64")
    with tempfile.TemporaryDirectory(prefix="route-cross-") as directory:
        results = list(verify(Path(directory), [args.only] if args.only else cross["FAMILIES"], args.controls_only))
    if args.require_all and not all(results):
        raise SystemExit("incomplete coverage with --require-all")


if __name__ == "__main__":
    main()
