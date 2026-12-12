#!/usr/bin/env python3
"""Compare the native and Windows generator check --json CLIs on Linux and Wine."""
import argparse
import hashlib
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
WINDOWS = BOOT / "targets/windows"
SOURCES = [name + ".oil" for name in "source expressions statements pe x64 main".split()]
sys.path.insert(0, str(HERE))
from cases import cases


def prepare(work, case):
    """Strip markers and compute coordinates before either compiler runs."""
    def source(text):
        return text.replace("@", "").replace("~", "").encode()

    work.mkdir()
    positions = {}
    base = 0
    for path, marked in case.files.items():
        target = work / path
        target.parent.mkdir(exist_ok=True)
        # Missing paths start at the next input byte and contribute no data.
        if marked is None:
            marked = "@"
        data = source(marked)
        if case.files[path] is not None:
            target.write_bytes(data)
        for mark in "@~":
            if mark in marked:
                if mark in positions or marked.count(mark) != 1:
                    raise ValueError(f"{case.name}: repeated marker {mark}")
                before = source(marked.partition(mark)[0])
                positions[mark] = dict(file=path, byte=len(before), combinedByte=base + len(before),
                                       line=before.count(b"\n") + 1,
                                       column=len(before.rsplit(b"\n", 1)[-1]) + 1)
        base += len(data) + 1
    if case.count:
        if positions or case.message:
            raise ValueError(f"{case.name}: unexpected diagnostic expectation")
        return dict(count=case.count, sourceBytes=base - 1, reused=0, diagnostics=[]), None
    return positions["@"], positions.get("~")


def run(command, cwd, status=0, env=None):
    proc = subprocess.run(command, cwd=cwd, input=b"", capture_output=True, env=env, timeout=60)
    # Some Wine versions announce their synchronization driver on stderr.
    stderr = proc.stderr.removeprefix(b"ntsync: up and running.\n") if env else proc.stderr
    if proc.returncode != status or stderr:
        raise AssertionError(f"{cwd.name}: expected exit {status} and empty stderr, got {proc}")
    return proc.stdout


def build(compiler, cwd, paths, name, env=None):
    output = run([*compiler, "build", *paths, "-o", name], cwd, env=env)
    if output or not (cwd / name).stat().st_size:
        raise AssertionError((name, output))
    return cwd / name


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError(f"duplicate JSON key in {pairs}")
    return obj


def check(work, case, compiler, expected, pe, host, env=None):
    paths = list(case.files)[:case.roots]
    status = 0 if case.count else 2
    raw = run([*compiler, "check", "--json", *paths], work, status, env)
    if not raw.endswith(b"\n") or raw.count(b"\n") != 1 or b"\r" in raw:
        raise AssertionError((host, case.name, raw))
    actual = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    want = dict(schema="oil.check.v1", ok=bool(case.count))
    if pe:
        want["status"] = status
    image = None
    if case.count:
        image = build(compiler, work, paths, host + (".exe" if pe else ".elf"), env).read_bytes()
        want.update(expected, imageBytes=len(image))
        if not pe:
            # Token accounting is specific to the native lexer.
            tokens = actual["tokens"]
            slots = actual["tokenSlots"]
            if type(tokens) != int or type(slots) != int or not 0 < tokens < slots:
                raise AssertionError((host, case.name, actual))
            want.update(tokens=tokens, tokenSlots=slots)
        common = {key: actual[key] for key in expected}
    else:
        message = (case.pe_message if pe else "") or case.message
        code = "check" if pe and case.code != "io" else case.code
        issue = dict(expected, code=code, message=message)
        if code == "io":
            issue["errno"] = 2
        want["diagnostics"] = [issue]
        common = {key: actual["diagnostics"][0][key] for key in expected}
    # Compare JSON types too. In Python, True == 1 and 2.0 == 2.
    if json.dumps(actual, sort_keys=True) != json.dumps(want, sort_keys=True):
        raise AssertionError(f"{host}/{case.name}: {compiler}\nexpected {want}\ngot {actual}")
    return common, raw, image


def exercise(tmp, host, native, pe, references, reports, env=None):
    accepted = matched = different = 0
    for case in cases():
        if env and case.unix_only:
            continue
        work = tmp / host / case.name
        expected, alternate = prepare(work, case)
        if native:
            common, _, _ = check(work, case, native, expected, False, host)
            if references.setdefault(case.name, common) != common:
                raise AssertionError(f"{host}/{case.name}: native hosts disagree")
        common, raw, image = check(work, case, pe, alternate or expected, True, host, env)
        if reports.setdefault(case.name, (raw, image)) != (raw, image):
            raise AssertionError(f"{host}/{case.name}: host-dependent PE JSON or image")
        reference = references[case.name]
        if alternate:
            if reference == common:
                raise AssertionError(f"{case.name}: expected distinct locations")
            different += 1
        elif reference != common:
            raise AssertionError((host, case.name, reference, common))
        elif case.count:
            accepted += 1
        else:
            matched += 1
    print(f"{host}: {accepted} successes, {matched} matching rejection locations, "
          f"{different} pinned location differences", flush=True)


def verify(tmp, hosts, wine):
    references, reports = {}, {}
    for source in SOURCES:
        shutil.copyfile(WINDOWS / source, tmp / source)
    exe = None
    for host, runner in hosts.items():
        (tmp / host).mkdir()
        seed = BOOT / "seeds" / ("oil-" + host)
        native = [*runner, build([*runner, seed], tmp, [BOOT / "oil.oil"], "oil-" + host)]
        pe = [*runner, build(native, tmp, SOURCES, "pe-" + host)]
        generated = build(pe, tmp, SOURCES, host + ".exe")
        if exe and exe.read_bytes() != generated.read_bytes():
            raise AssertionError(f"{host}: PE generator differs across hosts")
        exe = generated
        exercise(tmp, host, native, pe, references, reports)
    print(f"oil-pe.exe: {exe.stat().st_size} bytes, SHA-256 {hashlib.sha256(exe.read_bytes()).hexdigest()}")
    # Exercise staging even on builders without a Windows host or Wine.
    shutil.copyfile(exe, tmp / "oil-pe.exe")
    subprocess.run([sys.executable, "-IB", HERE / "windows.py", tmp], check=True)
    for case in cases():
        if not case.unix_only:
            staged = tmp / "pe-json" / case.name / "expected.bin"
            if staged.read_bytes() != reports[case.name][0]:
                raise AssertionError(f"{case.name}: staged Windows report differs from PE checker")
    if not wine:
        print("SKIP Windows x64 execution (set WINE)")
        return

    env = dict(os.environ, WINEPREFIX=str(tmp / "prefix"), WINEDEBUG="-all",
               WINEDLLOVERRIDES="winemenubuilder.exe=d;mscoree,mshtml=")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    try:
        # Only the prefix initialization can emit Wine setup messages.
        setup = subprocess.run([wine, exe.name, "build", *SOURCES, "-o", "stage.exe"],
                               cwd=tmp, env=env, input=b"", capture_output=True, timeout=90)
        if setup.returncode or setup.stdout or (tmp / "stage.exe").read_bytes() != exe.read_bytes():
            raise AssertionError(f"Wine self-build failed: {setup}")
        (tmp / "wine").mkdir()
        exercise(tmp, "wine", None, [wine, "../../stage.exe"], references, reports, env)
        print("Wine self-build and portable PE reports matched Linux byte for byte")
    finally:
        server = Path(wine).with_name("wineserver")
        if server.is_file():
            subprocess.run([server, "-w"], env=env, timeout=30, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both Linux generator hosts")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--require-wine", action="store_true", help="fail if Wine is unavailable")
    mode.add_argument("--no-wine", action="store_true", help="only run the Linux hosts")
    args = parser.parse_args()
    cpu = platform.machine()
    targets = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}
    if platform.system() != "Linux" or cpu not in targets:
        parser.error("run on Linux x64 or ARM64")
    hosts = {targets[cpu]: []}
    other = "aarch64" if cpu == "x86_64" else "x86_64"
    qemu = os.getenv("QEMU_" + other.upper()) or shutil.which("qemu-" + other)
    if qemu:
        hosts[targets[other]] = [os.path.abspath(shutil.which(qemu) or qemu)]
    elif args.both:
        parser.error(f"--both needs QEMU_{other.upper()}")
    else:
        print(f"SKIP {targets[other]} host (set QEMU_{other.upper()})")
    wine = os.getenv("WINE") or shutil.which("wine") or shutil.which("wine64")
    if args.no_wine:
        wine = None
    elif wine:
        wine = os.path.abspath(shutil.which(wine) or wine)
    elif args.require_wine:
        parser.error("--require-wine needs WINE")
    with tempfile.TemporaryDirectory(prefix="pe-json-") as folder:
        verify(Path(folder), hosts, wine)


if __name__ == "__main__":
    main()
