"""Stage the Windows-compatible check --json cases in a fresh Windows bundle."""

import argparse
from pathlib import Path
import platform
import runpy
import tempfile


HERE = Path(__file__).resolve().parent


def prepare(suite: Path) -> bytes:
    """Write pe-json/verify-json.cmd and return its expected completion line."""
    suite = suite.resolve()
    folder = suite / "pe-json"
    folder.mkdir()
    fixtures = runpy.run_path(str(HERE / "verify.py"))
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    seed = fixtures["BOOT"] / "seeds" / ("oil-linux-" + host)
    sources = [suite / name for name in fixtures["SOURCES"]]
    commands = [
        "@echo off",
        "setlocal EnableExtensions DisableDelayedExpansion",
        "set errorlevel=",
        'pushd "%~dp0" || exit /b 1',
        "mkdir actual || exit /b 1",
    ]

    def size(path, length):
        return fr'for %%F in ({path}) do if not "%%~zF"=="{length}" goto failed'

    accepted = rejected = 0
    with tempfile.TemporaryDirectory() as tmp:
        # Compile the very same sources that the Windows suite will rebuild.
        build = fixtures["build"]
        pe = build([seed], Path(tmp), sources, "pe")
        exe = build([pe], Path(tmp), sources, "oil-pe.exe")
        if exe.read_bytes() != (suite / "oil-pe.exe").read_bytes():
            raise AssertionError("Windows bundle and PE JSON generator disagree")
        for case in fixtures["cases"]():
            if case.unix_only:
                continue
            work = folder / case.name
            expected, alternate = fixtures["prepare"](work, case)
            _, raw, image = fixtures["check"](work, case, [pe], alternate or expected, True, "expected")
            (work / "expected.bin").write_bytes(raw)
            commands.extend([
                f"set test=check {case.name}",
                f"cd {case.name} || goto failed",
            ])
            # Enumerate the one Unicode subdirectory without asking cmd.exe
            # to decode its name using the active console code page.
            roots = list(case.files)[:case.roots]
            dirs = {Path(path).parent for path in roots} - {Path(".")}
            if dirs:
                directory, = dirs
                roots = [path.replace(f"{directory}/", "%units%/") for path in roots]
                commands.extend([
                    "set units=",
                    'for /d %%D in (*) do set "units=%%D"',
                    "if not defined units goto failed",
                ])
            paths = " ".join(f'"{path}"' for path in roots)
            # Windows fc.exe compares .bin and .exe in binary mode. Also
            # check lengths because Wine's fc.exe can ignore CRLF changes.
            commands.extend([
                fr"..\..\oil-pe.exe check --json {paths} >..\actual\report.bin 2>..\actual\error.bin",
                f'if not "%errorlevel%"=="{0 if case.count else 2}" goto failed',
                size(r"..\actual\error.bin", 0),
                size(r"..\actual\report.bin", len(raw)),
                r"fc.exe expected.bin ..\actual\report.bin >nul",
                'if not "%errorlevel%"=="0" goto failed',
            ])
            if image is not None:
                accepted += 1
                output = fr"..\actual\{case.name}.exe"
                commands.extend([
                    f"set test=build {case.name}",
                    fr"..\..\oil-pe.exe build {paths} -o {output} >..\actual\build.bin 2>..\actual\error.bin",
                    'if not "%errorlevel%"=="0" goto failed',
                    size(r"..\actual\error.bin", 0),
                    size(r"..\actual\build.bin", 0),
                    size(output, len(image)),
                    fr"fc.exe expected.exe {output} >nul",
                    'if not "%errorlevel%"=="0" goto failed',
                ])
            else:
                rejected += 1
            commands.append("cd .. || goto failed")

    report = f"PE JSON: {accepted} successes, {rejected} rejections"
    commands.extend([
        r"del actual\*.exe actual\*.bin",
        "rmdir actual || goto failed",
        "popd",
        f"echo {report}",
        "exit /b 0",
        ":failed",
        r"echo Failed to %test%. See pe-json\actual.",
        "popd",
        "exit /b 1",
    ])
    (folder / "verify-json.cmd").write_bytes(("\r\n".join(commands) + "\r\n").encode("ascii"))
    return report.encode("ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", type=Path, help="directory from targets/windows/verify.sh --bundle")
    prepare(parser.parse_args().suite)
