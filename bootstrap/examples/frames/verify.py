"""Pass binary frames through the locked project on a native host and optional Linux guest."""
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1] / "tools/oproject/oproject"


def project(action, *args):
    result = subprocess.run([PROJECT, action, HERE, *args], capture_output=True, check=True, timeout=30)
    report = json.loads(result.stdout)
    assert report["locked"] and report["ok"], report
    return report


def check(command):
    cases = [
        (b"", 1, b"missing byte 0"),
        (b"\x01", 1, b"missing byte 1"),
        (b"\x00\x00", 1, b"invalid channel 0"),
        (b"\x10\x00", 1, b"invalid channel 16"),
        (b"\x01\x00", 0, b"channel 1 bytes 0"),
        (b"\x03\x03A\x00B", 0, b"channel 3 bytes 3"),
        (b"\x0f\xff" + bytes(range(255)), 0, b"channel 15 bytes 255"),
        (b"\x01\x02A", 1, b"invalid payload length 1"),
        (b"\x01\x02ABC", 1, b"invalid payload length 3"),
        (b"\x01\xff" + bytes(range(256)), 1, b"invalid payload length 256"),
    ]
    for frame, status, output in cases:
        got = subprocess.run(command, input=frame, capture_output=True, timeout=10)
        assert (got.returncode, got.stdout, got.stderr) == (status, output + b"\n", b""), (got, frame[:5])
    print(f"Verified {len(cases)} binary inputs on {Path(command[-1]).name}")


def main():
    host = project("check")["target"]
    tests = project("test")["suite"]
    assert tests["passed"] == 3 and not tests["failed"], tests
    with tempfile.TemporaryDirectory() as temp:
        binary = Path(temp) / host
        project("build", "-o", binary)
        check([binary])
        if platform.system() == "Linux":
            arch, key = ("arm64", "QEMU_AARCH64") if host == "linux-x64" else ("x64", "QEMU_X86_64")
            if key in os.environ:
                guest = Path(temp) / ("linux-" + arch)
                project("build", "--target", guest.name, "-o", guest)
                check([os.environ[key], guest])


if __name__ == "__main__":
    main()
