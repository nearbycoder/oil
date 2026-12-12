"""Collect checked Darwin executables on Linux and replay them on an ARM64 Mac."""

import base64
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile


def test_environment():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("OIL_TEST_")}
    env.update(OIL_TEST_AB="longer", OIL_TEST_A="a=b λ", OIL_TEST_EMPTY="")
    return env


class Bundle:
    """Keep test inputs, including binary pipes, independent of the build path."""

    def __init__(self, folder):
        self.folder = folder
        self.cases = []

    def add(self, image, status, args=(), stdout=b"", data=b"", stderr=b"", *, name=None):
        if not self.folder:
            return
        target = self.folder / (name or image.name)
        if not target.exists():
            shutil.copyfile(image, target)
            target.chmod(0o755)
        # Only the two redirect fixtures use path arguments. They live in
        # a fresh working directory on the Mac, never at a Linux build path.
        argv = [a.name if isinstance(a, Path) else a for a in args]
        self.cases.append(dict(program=target.name, args=argv, status=status, **{
            key: base64.b64encode(value).decode("ascii")
            for key, value in (("stdin", data), ("stdout", stdout), ("stderr", stderr))
        }))

    def save(self):
        if self.folder:
            (self.folder / "cases.json").write_text(json.dumps(self.cases, indent=2) + "\n")


def replay(folder):
    folder = folder.resolve()
    cases = json.loads((folder / "cases.json").read_text())
    programs = sorted({case["program"] for case in cases})
    if not programs or any(Path(name).name != name for name in programs):
        raise ValueError("invalid program list")
    programs.remove("wc")  # The sample script already verified this image.
    for name in programs:
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", folder / name],
                       check=True, timeout=30)

    with tempfile.TemporaryDirectory() as work:
        (Path(work) / "input file").write_bytes(bytes(range(256)) * 16)
        for case in cases:
            name = case["program"]
            result = subprocess.run([folder / name, *case["args"]], cwd=work,
                                    input=base64.b64decode(case["stdin"]), capture_output=True,
                                    env=test_environment(), timeout=60)
            if result.returncode != case["status"]:
                raise RuntimeError(f"{name} {case['args']}: expected status {case['status']}, "
                                   f"got {result.returncode}, stderr {result.stderr[:200]!r}")
            for channel in ("stdout", "stderr"):
                actual = getattr(result, channel)
                expected = base64.b64decode(case[channel])
                if actual != expected:
                    raise RuntimeError(f"{name} {case['args']} {channel}: expected "
                                       f"{len(expected)} bytes {expected[:100]!r}, "
                                       f"got {len(actual)} bytes {actual[:100]!r}")
    print(f"Verified {len(programs)} additional signatures and {len(cases)} native executions")


if __name__ == "__main__":
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        sys.exit("Requires native macOS ARM64 Python")
    replay(Path(__file__).parent)
