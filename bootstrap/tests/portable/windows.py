"""Add the portable corpus to a fresh targets/windows/verify.sh --bundle suite."""

from pathlib import Path
import runpy
import shutil


HERE = Path(__file__).resolve().parent


def prepare(suite: Path) -> None:
    """Write portable/verify-portable.cmd and its inputs alongside oil-pe.exe."""
    if not (suite / "oil-pe.exe").is_file():
        raise FileNotFoundError(suite / "oil-pe.exe")
    folder = suite / "portable"
    folder.mkdir()
    fixtures = runpy.run_path(str(HERE / "verify.py"))
    programs, failures = fixtures["cases"]("windows-x64")
    named, plain, beyond_limits = fixtures["constant_limits"](folder)
    failures.extend(beyond_limits)
    for name in programs:
        shutil.copyfile(HERE / f"{name}.oil", folder / f"{name}.oil")
    programs[named.stem] = b"2048\n"

    commands = [
        "@echo off",
        "setlocal EnableExtensions DisableDelayedExpansion",
        "set errorlevel=",
        'pushd "%~dp0" || exit /b 1',
        "mkdir actual || exit /b 1",
    ]

    def build(name):
        commands.extend([
            f"set test=build {name}.oil",
            fr"..\oil-pe.exe build {name}.oil -o actual\{name}.exe",
            'if not "%errorlevel%"=="0" goto failed',
            fr"if not exist actual\{name}.exe goto failed",
        ])

    for name, expected in programs.items():
        (folder / f"{name}.bin").write_bytes(expected)
        build(name)
        # Windows fc compares .bin and .exe in binary mode. Wine's fc
        # lacks /b and can ignore CRLF changes, so check length as well.
        commands.extend([
            f"set test=run {name}.exe",
            fr".\actual\{name}.exe <nul >actual\output.bin",
            'if not "%errorlevel%"=="0" goto failed',
            fr'for %%F in (actual\output.bin) do if not "%%~zF"=="{len(expected)}" goto failed',
            fr"fc.exe {name}.bin actual\output.bin >nul",
            'if not "%errorlevel%"=="0" goto failed',
        ])
    build(plain.stem)
    commands.extend([
        "set test=constant limits image comparison",
        fr"fc.exe actual\{named.stem}.exe actual\{plain.stem}.exe >nul",
        'if not "%errorlevel%"=="0" goto failed',
    ])

    def reject(name, reason, exact):
        # For exact checks include both message delimiters in the search.
        needle = f": {reason} at byte " if exact else reason
        commands.extend([
            f"set test=reject {name}.oil",
            fr"..\oil-pe.exe build {name}.oil -o actual\invalid.exe >actual\output.bin 2>actual\error.bin",
            'if not "%errorlevel%"=="2" goto failed',
            r"if exist actual\invalid.exe goto failed",
            r'for %%F in (actual\output.bin) do if not "%%~zF"=="0" goto failed',
            fr'findstr.exe /l /c:"{needle}" actual\error.bin >nul',
            'if not "%errorlevel%"=="0" goto failed',
        ])

    exact = set(fixtures["record_option_rejections"]())
    for i, (reason, source) in enumerate(failures):
        (folder / f"bad{i}.oil").write_text(source + " fn main()->unit{}")
        reject(f"bad{i}", reason, (reason, source) in exact)
    wide_call = fixtures["WIDE_CALL"]
    shutil.copyfile(HERE / f"{wide_call}.oil", folder / f"{wide_call}.oil")
    reject(wide_call, "too many argument slots", True)
    commands.extend([
        r"del actual\*.exe actual\*.bin",
        "rmdir actual || goto failed",
        "popd",
        f"echo windows-x64: {len(programs)} executed, {len(failures) + 1} rejected",
        "exit /b 0",
        ":failed",
        r"echo Failed to %test%. See portable\actual.",
        "popd",
        "exit /b 1",
    ])
    (folder / "verify-portable.cmd").write_bytes(("\r\n".join(commands) + "\r\n").encode("ascii"))
