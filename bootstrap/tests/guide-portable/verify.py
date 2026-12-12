#!/usr/bin/env python3
"""Check the introductory Oil programs with the driver arguments in AGENTS.md."""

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


BOOT = Path(__file__).resolve().parents[2]
MAC = BOOT / "targets/macos"
WINDOWS = BOOT / "targets/windows"


def fence(document, language):
    match = re.search(rf"^```{language}\n(.*?)^```$", document, re.M | re.S)
    if not match:
        raise ValueError(f"Missing introductory {language} block")
    return match[1]


def arguments(block, name, driver):
    # Only the two literal compiler lines are data. Keep quotes and backslashes
    # intact and validate every argument before substituting temporary paths.
    if name == "windows-x64":
        tool, source, output = r".\oil-demo\oil.exe", r".\oil-demo\hello.oil", "$app"
    else:
        tool, source, output = '"$oil"', '"$out/main.oil"', '"$out/app"'
    commands = [words[1:] for words in map(str.split, block.splitlines()) if words[:1] == [tool]]
    check = driver["checkArgs"].copy()
    build = driver["buildArgs"].copy()
    if name != "windows-x64":
        assert "--all" in driver["checkModes"], name
        check.insert(2, "--all")
    if name == "linux":
        # The guide invokes the matching host seed, so the target is implicit.
        assert build[-2:] == ["--target", "{target}"], build
        build = build[:-2]
    paths = {"{source}": source, "{output}": output}
    expected = [[paths.get(arg, arg) for arg in args] for args in (check, build)]
    if commands != expected:
        raise AssertionError(f"AGENTS.md {name}: expected {expected}, got {commands}")
    return commands


def examples():
    guide = (BOOT.parent / "AGENTS.md").read_text(encoding="utf-8")
    sh = fence(guide, "sh")
    powershell = fence(guide, "powershell")
    drivers = json.loads((BOOT / "agent/profile/language.json").read_bytes())["drivers"]
    args = {name: arguments(block, name, drivers[name]) for name, block in
            (("linux", sh), ("macos-arm64", sh), ("windows-x64", powershell))}
    hello, = re.findall(r"""^\s*echo '([^'\n]+)' > "\$out/main\.oil"$""", sh, re.M)
    # PowerShell reuses hello.oil from the Windows installation panel.
    panels = (BOOT.parent / "scripts/installs.mjs").read_text(encoding="utf-8")
    demo, = re.findall(r"^const hello = (.*);$", panels, re.M)
    assert json.loads(demo) == hello, "The guide and installation demo use different programs"
    average = fence((BOOT.parent / "README.md").read_text(encoding="utf-8"), "oil")
    zero, count = re.subn(r"average\((\d+),\s*\d+\)", r"average(\1, 0)", average)
    assert count == 1, "Expected one example call to average"
    guard = r"if\s+requests\s*==\s*0\s*\{[^{}]*\}\s*else\s*\{([^{}]*)\}"
    unguarded, count = re.subn(guard, r"\1", average)
    assert count == 1, "Expected one zero-request guard"
    lookup = BOOT / "tests/result-options/lookup.oil"
    assert f"]({lookup.relative_to(BOOT.parent).as_posix()})" in guide
    return args, [("hello", hello + "\n", b"42\n"), ("average", average, b"128\n"),
                  ("zero", zero, b"0\n"), ("unguarded", unguarded, None),
                  ("lookup", lookup.read_text(encoding="utf-8"), lookup.with_suffix(".out").read_bytes())]


def native(*command):
    return subprocess.run(command, input=b"", capture_output=True, timeout=15)


def exercise(tmp, label, compiler, flags, programs, run=native, *, validate=None):
    work = tmp / label
    work.mkdir()
    check, build = flags
    # Both templates have been checked against the profile. Substitute only
    # the source and output operands, including their shell quoting.
    source_arg, output_arg = check[-1], build[-1]

    def invoke(*command, status=0):
        result = run(*command)
        assert (result.returncode, result.stderr) == (status, b""), (label, result)
        return result.stdout

    for name, text, expected in programs:
        source = work / (name + ".oil")
        source.write_bytes(text.encode())
        image = work / (name + ".exe" if label == "windows-x64" else name)
        paths = {source_arg: source, output_arg: image}
        status = 2 if expected is None else 0
        report = json.loads(invoke(compiler, *(paths.get(a, a) for a in check), status=status))
        assert report["schema"] == "oil.check.v1" and report["ok"] is (status == 0), report
        if label == "windows-x64":
            assert report["status"] == status, report
        if status:
            issue, = report["diagnostics"]
            assert issue["message"] == "possible division by zero", issue
            assert (issue["file"], issue["byte"]) == (str(source), text.encode().index(b"/")), issue
            continue

        assert report["diagnostics"] == [], report
        assert report["sourceBytes"] == source.stat().st_size, report
        output = invoke(compiler, *(paths.get(a, a) for a in build))
        assert output == b"", (image, output)
        assert report["imageBytes"] == image.stat().st_size > 0, report
        if validate:
            validate(image.read_bytes(), report["count"], name)
        else:
            actual = invoke(image)
            assert actual == expected, (image, expected, actual)
    action = "validated images only" if validate else "executed"
    print(f"{label}: hello, average, zero and lookup {action}, unguarded division rejected")


def verify(tmp):
    flags, programs = examples()
    seeds = BOOT / "seeds"
    apple = seeds / "oil-macos-arm64"
    machine = platform.machine()
    if (platform.system(), machine) == ("Darwin", "arm64"):
        exercise(tmp, "macos-arm64", apple, flags["macos-arm64"], programs)
        return
    if platform.system() != "Linux" or machine not in ("x86_64", "aarch64"):
        raise SystemExit("Run on Linux x64, Linux ARM64 or Apple silicon")

    host, guest = ("x64", "arm64") if machine == "x86_64" else ("arm64", "x64")
    seed = seeds / f"oil-linux-{host}"
    exercise(tmp, f"linux-{host}", seed, flags["linux"], programs)
    cpu = "aarch64" if guest == "arm64" else "x86_64"
    qemu = os.getenv("QEMU_" + cpu.upper()) or shutil.which("qemu-" + cpu)
    if qemu:
        exercise(tmp, f"linux-{guest}-qemu", seeds / f"oil-linux-{guest}", flags["linux"],
                 programs, lambda *args: native(qemu, *args))
    else:
        print(f"SKIP linux-{guest} (set QEMU_{cpu.upper()})")

    pe = tmp / "oil-pe"
    sources = [WINDOWS / f"{s}.oil" for s in "source expressions statements pe x64 main".split()]
    subprocess.run([seed, "build", *sources, "-o", pe], check=True, timeout=30)
    check_pe = runpy.run_path(str(WINDOWS / "verify.py"))["check_pe"]
    # Lookup passes tagged values, so PE uses its extended frame and unwind record.
    exercise(tmp, "windows-x64", pe, flags["windows-x64"], programs,
             validate=lambda data, count, name: check_pe(
                 data, False, helpers=count - 1, extended=name == "lookup"))

    sys.path.insert(0, str(MAC))
    from verify_shared import execute, verify_image
    sys.path.pop(0)
    if host == "arm64" or qemu:
        runner = [] if host == "arm64" else [qemu]

        def adapted(program, *args):
            return execute(tmp, runner, program.read_bytes(), args=args)

        exercise(tmp, "macos-arm64-linux-adapter", apple, flags["macos-arm64"], programs, adapted)
    else:
        cross = tmp / "darwin"
        subprocess.run([MAC / "rebuild.sh", cross], env=dict(os.environ, OIL_SEED=str(seed)),
                       check=True, timeout=60)
        exercise(tmp, "macos-arm64-cross", cross / "oil-cross", flags["macos-arm64"], programs,
                 validate=lambda data, count, name: verify_image(data))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable test assertions")
    with tempfile.TemporaryDirectory(prefix="oil guide ") as directory:
        verify(Path(directory).resolve())
