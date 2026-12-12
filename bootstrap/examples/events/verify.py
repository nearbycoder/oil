"""Check all button IDs at every mixer state and compare the exact JSON trace."""

import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1] / "tools/oproject/oproject"


def project(action, *args):
    report = json.loads(subprocess.check_output([PROJECT, action, HERE, *args], timeout=30))
    assert report["locked"] and report["ok"], report
    return report


def expected(sequence):
    level, muted = 2, False
    events = []
    for code in sequence:
        target = code - ord("0")
        event = {"id": target}
        if not 0 <= target <= 9:
            event = {"byte": code, "error": "invalid"}
        elif target == 3:
            muted = not muted
            event["action"] = {"setMuted": muted}
        elif target in (1, 2):
            candidate = level + (-1 if target == 1 else 1)
            if muted or not 0 <= candidate <= 5:
                event["error"] = "disabled"
            else:
                level = candidate
                event["action"] = {"setLevel": level}
        else:
            event["error"] = "missing"
        event["state"] = {"level": level, "muted": muted}
        events.append(event)
    trace = {"events": events, "final": {"level": level, "muted": muted}}
    return json.dumps(trace, separators=(",", ":")).encode() + b"\n"


def verify(command):
    sequences = [b"", b"231931", b"111222211", b'3"2\xff931']
    for prefix in (b"11", b"1", b"", b"2", b"22", b"222"):
        for mute in (b"", b"3"):
            for button in b"0123456789":
                sequences.append(prefix + mute + bytes([button]))
    for inputs in ([], sequences):
        run = subprocess.run([*command, *inputs], capture_output=True, timeout=10, check=True)
        assert not run.stderr, run.stderr
        lines = run.stdout.splitlines(keepends=True)
        cases = inputs or [b"231931"]
        assert len(lines) == len(cases), len(lines)
        for sequence, line in zip(cases, lines):
            assert line == expected(sequence), (sequence, line)
    print(f"{Path(command[-1]).name} passed {len(sequences) + 1} replays")


def main():
    report = project("test")
    assert report["suite"]["passed"] == 4 and report["suite"]["failed"] == 0, report
    host = report["target"]
    with tempfile.TemporaryDirectory() as temp:
        binary = Path(temp) / host
        project("build", "-o", binary)
        verify([binary])
        if platform.system() == "Linux":
            if host == "linux-x64":
                target, key = "linux-arm64", "QEMU_AARCH64"
            else:
                target, key = "linux-x64", "QEMU_X86_64"
            guest = Path(temp) / target
            project("build", "--target", target, "-o", guest)
            if key in os.environ:
                verify([os.environ[key], guest])
            else:
                print(f"{target} built, set {key} to run it")


if __name__ == "__main__":
    main()
