"""SSH forced command for a trusted Oil build machine on an ARM64 Mac.

Install beside verify-macos.sh, verify-samples.sh and native_suite.py.
The signing checks verify the images' integrity, not their origin. The
sender must be trusted to run native code as this user.
"""

from pathlib import Path
import io
import os
import re
import signal
import subprocess
import sys
import tarfile
import tempfile

LIMIT = 32 * 1024 * 1024
SAMPLES = {"args", "hello", "mirror", "stream", "packed-stream", "wc"}
IMAGE = re.compile(r"(?:target-(?:x64|arm64)-[0-9]+|(?:arenas-target|pixels-target|packed|imports-ordered)-(?:x64|arm64))")
SCRIPTS = {"verify-macos.sh", "verify-samples.sh", "native_suite.py"}


def unpack(data, folder):
    """Accept flat, uncompressed bundles. Only use the installed test scripts."""
    if len(data) > LIMIT:
        raise ValueError("bundle too large")
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        for item in archive:
            if item.isdir() and item.name == ".":
                continue
            name = item.name.removeprefix("./")
            if (not item.isfile() or item.size < 0 or item.size > LIMIT or
                    item.sparse is not None or name in seen or len(seen) >= 512):
                raise ValueError("invalid or duplicate file")
            seen.add(name)
            if name in SCRIPTS:
                continue
            if name != "cases.json" and name not in SAMPLES and not IMAGE.fullmatch(name):
                raise ValueError("unexpected bundle member")
            content = archive.extractfile(item).read()
            if name != "cases.json" and content[:8] != bytes.fromhex("cffaedfe0c000001"):
                raise ValueError("expected ARM64 Mach-O")
            output = folder / name
            output.write_bytes(content)
            output.chmod(0o600 if name == "cases.json" else 0o700)
    if not SAMPLES.issubset(seen) or "cases.json" not in seen:
        raise ValueError("incomplete bundle")


def main():
    command = os.environ.get("SSH_ORIGINAL_COMMAND")
    if command == "oil-darwin-info":
        subprocess.run(["/usr/bin/uname", "-sm"], check=True)
        subprocess.run(["/usr/bin/sw_vers", "-productVersion"], check=True)
        return 0
    if command != "oil-darwin-check":
        sys.exit("Only oil-darwin-info and oil-darwin-check are supported")
    tools = Path(__file__).resolve().parent
    signal.alarm(120)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        unpack(sys.stdin.buffer.read(LIMIT + 1), folder)
        for script in SCRIPTS:
            (folder / script).write_bytes((tools / script).read_bytes())
        return subprocess.run(["/bin/sh", tools / "verify-macos.sh", "--suite", folder],
                              cwd=folder, stdin=subprocess.DEVNULL).returncode


if __name__ == "__main__":
    sys.exit(main())
