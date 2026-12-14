"""Verify the host seed and reuse only a matching omac from a private cache."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
MAC = BOOT / "targets/macos"
sys.path.insert(0, str(HERE))
from app import Error, atomic, digest, key, load, private_dir, regular, require


def dependencies(seed):
    # Keep in sync with build.sh and assemble.py. Neither SDK discovery
    # nor the installed tool needs Git, the checkout or this launcher.
    files = {seed, BOOT / "SHA256SUMS", BOOT / "oil.oil", BOOT / "lib/ascii.oil"}
    for names, folder in [
        ("manifest.oil order.oil imports.oil main.oil", BOOT / "tools/opack"),
        ("main.oil compiler.oil pack.oil launcher.oil new.oil prepare.py templates/cli.oil",
         BOOT / "tools/odriver"),
        ("build.sh assemble.py app.py checkout.py omac", HERE),
        ("bindings.py runtime.m profile.m", MAC / "appkit"),
    ]:
        files.update(folder / name for name in names.split())
    files.update(MAC.glob("*.oil"))
    files.update(HERE.glob("*.oil"))
    for folder in ("mac-app", "peek"):
        files.update(p for p in (HERE / folder).rglob("*") if p.is_file())
    return {p.relative_to(BOOT.parent).as_posix(): regular(p) for p in sorted(files)}


def verify_revision(revision, sources):
    require(re.fullmatch("[a-f0-9]{40}", revision), "set OMAC_REVISION to the full source commit")
    git = ["git", "-C", BOOT.parent]
    head = subprocess.check_output(git + ["rev-parse", "HEAD"]).decode().strip()
    require(head == revision, "OMAC_REVISION does not match checkout HEAD")
    listing = subprocess.check_output(git + ["ls-tree", "-rz", revision, "--", *sources])
    tree = {}
    for record in listing.split(b"\0")[:-1]:
        attrs, name = record.split(b"\t", 1)
        tree[name.decode()] = attrs.split()[2].decode()
    for name, data in sources.items():
        blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        require(tree.get(name) == blob, f"source differs from OMAC_REVISION at {name}")


def executable():
    host = {("Linux", "x86_64"): "linux-x64", ("Linux", "aarch64"): "linux-arm64",
            ("Darwin", "arm64"): "macos-arm64"}.get((platform.system(), platform.machine()))
    require(host, "use native Apple silicon or Linux x64/ARM64, without Rosetta")
    seed = BOOT / "seeds" / ("oil-" + host)
    files = dependencies(seed)
    pin = os.environ.get("OMAC_REVISION")
    if pin:
        verify_revision(pin, files)
    sums = files["bootstrap/SHA256SUMS"].decode().splitlines()
    expected = digest(files["bootstrap/seeds/" + seed.name]) + "  seeds/" + seed.name
    require(expected in sums, "host compiler SHA-256 does not match bootstrap/SHA256SUMS")
    inputs = key(host, pin, {name: digest(raw) for name, raw in files.items()})
    base = "Library/Caches/org.oillang.omac" if host == "macos-arm64" else ".cache/oil/omac"
    cache = private_dir(Path(os.environ.get("OMAC_CACHE_DIR") or Path.home() / base).absolute())
    driver = cache / ("omac-" + inputs)
    meta = driver.with_suffix(".json")
    if driver.is_file() and not driver.is_symlink() and driver.stat().st_mode & stat.S_IXUSR:
        if load(meta) == {"inputs": inputs, "sha256": digest(driver.read_bytes())}:
            return driver
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        built = Path(tmp) / "omac"
        args = [] if host == "macos-arm64" else ["--cross"]
        subprocess.run([HERE / "build.sh", *args, built], check=True)
        require(files == dependencies(seed), "compiler inputs changed during build")
        pin_data = {"inputs": inputs, "sha256": digest(built.read_bytes())}
        os.replace(built, driver)
        atomic(meta, json.dumps(pin_data).encode())
    return driver


if __name__ == "__main__":
    try:
        tool = str(executable())
        os.execv(tool, [tool, *sys.argv[1:]])
    except (Error, OSError, subprocess.CalledProcessError) as exc:
        print(f"omac: {exc}", file=sys.stderr)
        sys.exit(2)
