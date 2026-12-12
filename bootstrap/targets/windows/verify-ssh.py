#!/usr/bin/env python3
"""Build the Windows test bundle on Linux and run it on a Windows x64 SSH host."""

import argparse
import hashlib
from pathlib import Path
import re
import runpy
import secrets
import subprocess
import tarfile
import tempfile


HERE = Path(__file__).resolve().parent
OPTIONS = ["-oBatchMode=yes", "-oConnectTimeout=10", "-oStrictHostKeyChecking=yes"]


def run_suite(host, suite):
    # The caller supplies a new, locally built suite. Only fixed relative
    # paths, random hexadecimal characters and a digest enter remote commands.
    command = (suite / "verify.cmd").read_bytes()
    expected, = re.findall(rb"^echo (Passed \d+ Windows x64 cases)\r?$", command, re.M)
    runpy.run_path(str(HERE.parents[1] / "tests/portable/windows.py"))["prepare"](suite)
    portable = (suite / "portable/verify-portable.cmd").read_bytes()
    report, = re.findall(rb"^echo (windows-x64: \d+ executed, \d+ rejected)\r?$", portable, re.M)
    name = "AppData/Local/Temp/oil-check-" + secrets.token_hex(16)
    ssh = ["ssh", "-T", *OPTIONS, host, "powershell.exe -NoProfile -NonInteractive -Command -"]
    sftp = ["sftp", "-b", "-", *OPTIONS, host]

    def remote(script):
        block = ("& {\n$ErrorActionPreference = 'Stop'\n"
                 f"$dir = Join-Path $env:USERPROFILE '{name}'\n"
                 + script + "\n}\n\n")
        result = subprocess.run(ssh, input=block.encode(), stdout=subprocess.PIPE, timeout=600)
        print(result.stdout.decode(errors="replace").rstrip(), flush=True)
        result.check_returncode()
        return result.stdout.splitlines()

    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "suite.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(suite, arcname="suite")
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        subprocess.run(sftp, input=f"mkdir {name}\n".encode(), check=True, timeout=30)
        try:
            subprocess.run(sftp, input=f"put suite.tar.gz {name}/\n".encode(),
                           cwd=tmp, check=True, timeout=120)
            lines = remote(f"""
if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {{ throw 'Requires Windows x64' }}
Set-Location -LiteralPath $dir
cmd.exe /d /c ver
if ((Get-FileHash suite.tar.gz -Algorithm SHA256).Hash -ne '{digest}') {{ throw 'Bundle mismatch' }}
tar.exe -xzf suite.tar.gz
if ($LASTEXITCODE -ne 0) {{ exit $LASTEXITCODE }}
Set-Location suite
cmd.exe /d /c verify.cmd
if ($LASTEXITCODE -ne 0) {{ exit $LASTEXITCODE }}
cmd.exe /d /c portable\\verify-portable.cmd
exit $LASTEXITCODE""")
            if lines.count(expected) != 1 or lines.count(report) != 1:
                raise RuntimeError("Missing Windows suite confirmation")
        finally:
            lines = remote("""
Remove-Item -LiteralPath $dir -Recurse -Force
if (Test-Path -LiteralPath $dir) { throw 'Cleanup failed' }
Write-Output 'Removed Windows test directory'""")
            if b"Removed Windows test directory" not in lines:
                raise RuntimeError(f"Check temporary directory {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ssh_host")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.ssh_host):
        parser.error("use an SSH host alias")
    with tempfile.TemporaryDirectory() as tmp:
        suite = Path(tmp) / "windows"
        subprocess.run([HERE / "verify.sh", "--bundle", suite], check=True)
        run_suite(args.ssh_host, suite)


if __name__ == "__main__":
    main()
