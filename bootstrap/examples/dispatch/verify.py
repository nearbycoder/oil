"""Compare native bay lookups with the oarray control on both Linux targets."""
import os
from pathlib import Path
import platform
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOADS = (HERE / "loads.oprotocol").read_bytes()
SPACE = HERE / "space.oil"
STRICT = ("--must-use", "--strict-borrows")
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


def check_rejections(folder, protocol, arrays, compiler, specialized):
    bad = LOADS.replace(b"footprint = pallet_slots;", b"")
    at = bad.index(b"}", bad.index(b"impl Freight for Pallet"))
    run(*protocol, data=bad, error=f"missing_method {at}\n".encode())

    # All three errors point into the first file, even when the callback
    # declaration in the second file is the only change.
    space = SPACE.read_bytes()

    def reject(loads, helpers, error):
        first, second = folder / "bad-loads.oil", folder / "bad-space.oil"
        first.write_bytes(loads)
        second.write_bytes(helpers)
        run(*compiler, "check", *STRICT, first, second, error=error)
        run(*arrays, data=loads + helpers, error=error)

    bad = specialized.replace(b"array_get(free, bay)", b"free[3]", 1)
    at = bad.index(b"3]")
    reject(bad, space, f"array index out of bounds {at}\n".encode())
    bad = space.replace(b"-> u64 { slots }", b"-> u64 needs { stdout } { print(slots); slots }")
    at = specialized.index(b"standard)")
    reject(specialized, bad, f"callback must be pure {at}\n".encode())
    arm = b'none { print(" insufficient space") }'
    bad = specialized.replace(arm, b"", 1)
    at = bad.index(b"}", specialized.index(arm))
    reject(bad, space, f"missing match arm {at}\n".encode())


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
        folder = tmp / cpu
        folder.mkdir()
        protocol = [*runner, tmp / f"oprotocol-{cpu}"]
        arrays = [*runner, tmp / f"oarray-{cpu}"]
        compiler = [*runner, ROOT / "seeds" / f"oil-{cpu}"]
        specialized = run(*protocol, data=LOADS)
        lowered = run(*arrays, data=specialized + SPACE.read_bytes())
        assert specialized.count(b"array_get(free, bay)") == 2 and b"array_get" not in lowered
        stages = specialized, lowered
        if reference is None:
            reference = stages
        else:
            assert stages == reference, "The two CPUs produced different Oil source"
        loads, control = folder / "loads.oil", folder / "lowered.oil"
        loads.write_bytes(specialized)
        control.write_bytes(lowered)
        for mode, sources in (("native", [loads, SPACE]), ("oarray", [control])):
            run(*compiler, "check", *STRICT, *sources)
            for target in targets:
                image = folder / f"{mode}-{target}"
                run(*compiler, "build", *STRICT, *sources, "-o", image, "--target", target)
                binary = image.read_bytes()
                assert images.setdefault((mode, target), binary) == binary, image
                if target in runners:
                    actual = run(*runners[target], image)
                    assert actual == EXPECTED, (image, actual)
        check_rejections(folder, protocol, arrays, compiler, specialized)
        print(f"{cpu} passed native and oarray dispatch output and four rejection cases")
    if guest not in runners:
        print(f"Built {guest} images. Set {key} to execute them and compare both compilers.")


with tempfile.TemporaryDirectory() as folder:
    verify(Path(folder))
