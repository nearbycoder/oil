"""Run both preprocessors, the seed and the resulting dispatch program."""
import os
from pathlib import Path
import platform
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOADS = (HERE / "loads.oprotocol").read_bytes()
SPACE = (HERE / "space.oil").read_bytes()
EXPECTED = b"""bay 0 accepted, free 0
bay 1 accepted, free 1
bay 1 accepted, free 0
bay 1 insufficient space
bay 2 insufficient space
unknown bay 3
"""


def run(*cmd, data=b"", error=b""):
    p = subprocess.run(cmd, input=data, capture_output=True, timeout=30)
    assert p.returncode == (2 if error else 0) and p.stderr == error, p
    if error:
        assert not p.stdout, p
    return p.stdout


def lower(protocol, arrays):
    specialized = run(*protocol, data=LOADS)
    source = specialized + SPACE
    lowered = run(*arrays, data=source)

    # Derive the expected byte offsets from the input to each pass.
    bad = LOADS.replace(b"footprint = pallet_slots;", b"")
    at = bad.index(b"}", bad.index(b"impl Freight for Pallet"))
    run(*protocol, data=bad, error=f"missing_method {at}\n".encode())
    bad = source.replace(b"array_get(free, bay)", b"free[3]", 1)
    at = bad.index(b"3]")
    run(*arrays, data=bad, error=f"array index out of bounds {at}\n".encode())
    bad = source.replace(b"-> u64 { slots }", b"-> u64 needs { stdout } { print(slots); slots }")
    at = bad.index(b"standard)")
    run(*arrays, data=bad, error=f"callback must be pure {at}\n".encode())
    arm = b'none { print(" insufficient space") }'
    bad = source.replace(arm, b"", 1)
    at = bad.index(b"}", source.index(arm))
    run(*arrays, data=bad, error=f"missing match arm {at}\n".encode())
    return specialized, lowered


def verify(tmp):
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "aarch64"):
        raise SystemExit("Run on Linux x64 or ARM64")
    if platform.machine() == "x86_64":
        host, guest, key = "linux-x64", "linux-arm64", "QEMU_AARCH64"
    else:
        host, guest, key = "linux-arm64", "linux-x64", "QEMU_X86_64"
    targets = (host, guest)
    runners = {host: []}
    if os.getenv(key):
        runners[guest] = [os.environ[key]]
    for cpu in targets:
        for name in ("oprotocol", "oarray"):
            run(ROOT / "tools" / name / "build.sh", tmp / f"{name}-{cpu}", cpu)

    reference, images = None, {}
    for cpu, runner in runners.items():
        stages = lower([*runner, tmp / f"oprotocol-{cpu}"], [*runner, tmp / f"oarray-{cpu}"])
        if reference is None:
            reference = stages
        else:
            assert stages == reference, "The two CPUs produced different Oil source"
        path = tmp / f"dispatch-{cpu}.oil"
        path.write_bytes(stages[1])
        compiler = [*runner, ROOT / "seeds" / f"oil-{cpu}"]
        run(*compiler, "check", path)
        for target in targets:
            image = tmp / f"{cpu}-to-{target}"
            run(*compiler, "build", path, "-o", image, "--target", target)
            binary = image.read_bytes()
            assert images.setdefault(target, binary) == binary
            if target in runners:
                actual = run(*runners[target], image)
                assert actual == EXPECTED, actual
        print(f"{cpu} passed both lowering stages, four refusals and dispatch output")
    if guest not in runners:
        print(f"Built {guest} images. Set {key} to execute them and compare both compilers.")


with tempfile.TemporaryDirectory() as folder:
    verify(Path(folder))
