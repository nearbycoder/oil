#!/usr/bin/env python3
"""Run shared generic record tests and report per-target coverage on Linux."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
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
from cases import ERRORS, programs, rejections


def invoke(command, env=None):
    return subprocess.run(command, input=b"", capture_output=True, timeout=60, env=env)


def build(work, target, tool, run, name, source):
    """Return a checked image or one located diagnostic. Crashes never count as gaps."""
    path = work / (name + ".oil")
    dest = work / (name + (".exe" if target == "pe" else ".bin"))
    path.write_text(source)
    linux, wasm = target.startswith("linux"), target.startswith("wasm")
    flags = STRICT if linux or target == "macos" else []
    suffix = ["--target", target] if linux else []
    if wasm:
        mode = ["--runtime"] if target == "wasm-runtime" else []
        args = [*mode, "--locations"]
    else:
        check = run([tool, "check", "--json", *flags, path])
        assert check.returncode in (0, 2) and not check.stderr, check
        report = json.loads(check.stdout)
        assert report["schema"] == "oil.check.v1" and report["ok"] is (check.returncode == 0), report
        args = ["build", *flags]
    result = run([tool, *args, path, "-o", dest, *suffix])
    assert result.returncode in (0, 2) and not result.stdout, result
    if not wasm:
        assert result.returncode == check.returncode, (check, result)
    if result.returncode == 0:
        assert not result.stderr and dest.stat().st_size, result
        if not wasm:
            assert report["diagnostics"] == [], report
            if not linux or target == LINUX[platform.machine()]:
                assert report["imageBytes"] == dest.stat().st_size, (path, report)
        return dest, None

    assert not dest.exists(), f"failed build left {dest}"
    if wasm:
        match = re.fullmatch(rb"input 1:(\d+):(\d+): (.+) (\d+)\n", result.stderr)
        assert match, result
        line, column, reason, offset = match.groups()
        line, column, reason, offset = int(line), int(column), reason.decode(), int(offset)
    else:
        issue, = report["diagnostics"]
        reason, offset = issue["message"], issue["byte"]
        line, column = issue["line"], issue["column"]
        assert issue["file"] == str(path) and issue["combinedByte"] == offset, report
        if target == "pe":
            error = f"{path}:{line}:{column}: {reason} at byte {offset}\n"
        else:
            error = f"{reason} {offset}\n"
        assert result.stderr == error.encode(), (report, result)
    data = source.encode()
    assert reason and 0 <= offset <= len(data), result
    before = data[:offset]
    assert (line, column) == (before.count(b"\n") + 1, offset - before.rfind(b"\n")), result
    return None, (line, column, reason)


def exercise(tmp, target, tool, run, execute, runtime):
    work = tmp / target
    work.mkdir()
    native = target in LINUX.values() or target == "macos"
    if target == "pe":
        check_pe = runpy.run_path(str(BOOT / "targets/windows/verify.py"))["check_pe"]

    def test(name, source, expected):
        image, issue = build(work, target, tool, run, name, source)
        if image:
            if target == "pe":
                check_pe(image.read_bytes(), False, helpers=source.count("fn ") - 1, extended=True)
            if execute:
                result = execute([image])
                assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), (image, expected, result)
        return image, issue

    passed, gaps = [], []
    rejected = 0
    for name, generic, concrete, expected in programs():
        control, issue = test(name + "-control", concrete, expected)
        assert control, (target, name, "concrete control failed", issue)
        image, issue = test(name, generic, expected)
        if not image:
            assert not native, (target, name, issue)
            line, column, message = issue
            gaps.append(f"{name} at {line}:{column} ({message!r})")
            continue
        assert image.read_bytes() == control.read_bytes(), f"{target}/{name}: different concrete image"
        passed.append(name)
        for case, source, expected_issue in rejections(name, generic, target.startswith("wasm")):
            path, issue = build(work, target, tool, run, "bad-" + case, source)
            assert not path and issue == expected_issue, (target, case, expected_issue, issue, path)
            rejected += 1
    action = f"executed via {runtime}" if execute else f"built only, missing {runtime}"
    print(f"{target}: {action}, {len(passed) + len(gaps)} controls, "
          f"{len(passed)} matching generic images ({', '.join(passed) or 'none'}), "
          f"{rejected}/{sum(map(len, ERRORS.values()))} invalid substitutions checked", flush=True)
    if gaps:
        print("  generic gaps: " + ", ".join(gaps), flush=True)
    return bool(execute) and not gaps


def prefix(machine):
    if machine == platform.machine():
        return []
    key = "QEMU_" + machine.upper()
    qemu = os.getenv(key) or shutil.which("qemu-" + machine)
    return [qemu] if qemu else None


def macos(tmp):
    folder = tmp / "darwin"
    subprocess.run([MAC / "rebuild.sh", folder], timeout=60, check=True)
    sys.path.insert(0, str(MAC))
    from verify_shared import execute
    sys.path.pop(0)
    runner = prefix("aarch64")
    if runner is None:
        return exercise(tmp, "macos", folder / "oil-cross", invoke, None, "QEMU_AARCH64")

    def adapted(command):
        return execute(tmp, runner, command[0].read_bytes(), args=command[1:])

    return exercise(tmp, "macos", folder / "oil-macos", adapted, adapted, "Linux ARM64 adapter")


def windows(tmp, compiler):
    wine = os.getenv("WINE") or shutil.which("wine") or shutil.which("wine64")
    if not wine:
        return exercise(tmp, "pe", compiler, invoke, None, "Wine")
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
        return exercise(tmp, "pe", compiler, invoke, run, "Wine")
    finally:
        server = Path(shutil.which(wine) or wine).with_name("wineserver")
        if server.is_file():
            subprocess.run([server, "-w"], env=env, check=True, timeout=30)


def verify(tmp, selected):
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
                yield exercise(tmp, target, native, invoke, None, "QEMU_" + machine.upper())
            elif runner:
                tool = compile_tool(seed, tmp / ("oil-" + target), [BOOT / "oil.oil"], target)

                def emulated(command):
                    return invoke([*runner, *command])

                yield exercise(tmp, target, tool, emulated, emulated, "qemu-" + machine)
            else:
                yield exercise(tmp, target, native, invoke, invoke, "native Linux")
    if "macos" in selected:
        yield macos(tmp)

    def generator(folder, parts):
        sources = [BOOT / "targets" / folder / (part + ".oil") for part in parts.split()]
        return compile_tool(native, tmp / ("oil-" + folder), sources)

    if "wasm" in selected:
        wasm = generator("wasm", "source binary compile")

        def node(command):
            return invoke(["node", HERE.parent / "portable/run.mjs", *command])

        for mode in ("wasm", "wasm-runtime"):
            yield exercise(tmp, mode, wasm, invoke, node if shutil.which("node") else None, "Node")
    if "pe" in selected:
        yield windows(tmp, generator("windows", "source expressions statements pe x64 main"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=FAMILIES, help="select one compiler family")
    parser.add_argument("--require-all", action="store_true", help="require all selected generic executions")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable Python assertions")
    if platform.system() != "Linux" or platform.machine() not in LINUX:
        parser.error("run on Linux x64 or ARM64")
    with tempfile.TemporaryDirectory(prefix="generic-cross-") as directory:
        results = list(verify(Path(directory), [args.only] if args.only else FAMILIES))
    if args.require_all and not all(results):
        raise SystemExit("incomplete generic coverage with --require-all")


if __name__ == "__main__":
    main()
