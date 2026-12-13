"""Build reproducible Linux Relay downloads using the pinned Crude sources."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import runpy
import subprocess
import tarfile
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OIL = ROOT / "bootstrap/tools/oil/oil"
CHECK = runpy.run_path(str(HERE / "verify.py"))
HOSTS = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}
EXECUTABLES = {"bin/relay", "desktop", "init.sh"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def checksums(files):
    return "".join(f"{digest(data)}  {name}\n" for name, data in sorted(files.items())).encode()


def pack(dest, prefix, files):
    with dest.open("xb") as out, gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=0) as z:
        with tarfile.open(fileobj=z, mode="w") as tar:
            for path, data in sorted(files.items()):
                info = tarfile.TarInfo(prefix + "/" + path)
                info.size = len(data)
                info.mode = 0o755 if path in EXECUTABLES else 0o644
                tar.addfile(info, io.BytesIO(data))


def exercise(archive, folder, files, runner):
    # Extract only the exact names, modes and bytes just packaged. Test
    # with a fresh data directory outside the build and no compiler.
    with tarfile.open(archive, "r:gz") as tar:
        assert tar.getnames() == [folder.name + "/" + key for key in sorted(files)]
        for member in tar:
            name = member.name.split("/", 1)[1]
            assert member.isreg() and member.mode == (0o755 if name in EXECUTABLES else 0o644)
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            data = tar.extractfile(member).read()
            assert data == files[name]
            path.write_bytes(data)
            path.chmod(member.mode)
    subprocess.run(["sha256sum", "-c", "--quiet", "SHA256SUMS"], cwd=folder, check=True)
    data = folder / "data"
    subprocess.run([folder / "init.sh", data], cwd=folder, check=True)
    sam = (data / "sam.key").read_text().strip()
    avery = (data / "avery.key").read_text().strip()
    server = [*runner, folder / "bin/relay", folder / "index.html"]
    api = CHECK["api"]
    with CHECK["serving"](server, data) as port:
        def preview():
            cmd = [*runner, "./desktop", str(port), "data/sam.key", "--preview"]
            frame = subprocess.check_output(cmd, cwd=folder, timeout=15)
            assert frame.startswith(b"\x89PNG\r\n\x1a\n")
            return digest(frame)

        assert api(port, None, path="/") == files["index.html"]
        before = preview()
        with CHECK["subscribe"](port, sam) as socket:
            assert CHECK["message"](socket) == api(port, sam)
            changed = api(port, avery, "POST", "/api/move", dict(revision=1, id=1, lane=2))
            assert CHECK["message"](socket) == dict(changed, me=2)
            assert changed["revision"] == 2 and preview() != before
    with CHECK["serving"](server, data) as port:
        assert api(port, avery) == changed
    return before


def bundle(target, host, work, app, dest, release, env):
    name = "relay-" + target
    build = work / name
    build.mkdir()
    package = build / "server.tar.gz"
    command = [OIL, "package", app / "project", "-o", package, "--target", target]
    receipt = json.loads(subprocess.check_output(command, cwd=ROOT, env=env))
    assert receipt["sha256"] == digest(package.read_bytes()) and receipt["passed"] >= 2
    with tarfile.open(package, "r:gz") as tar:
        files = {key: tar.extractfile(key).read() for key in ("bin/relay", "Oil.lock", "tests.json")}
        files["server.json"] = tar.extractfile("manifest.json").read()
    manifest = json.loads(files["server.json"])
    assert manifest["target"] == target and manifest["flags"] == ["--checked"]
    assert manifest["files"]["bin/relay"]["sha256"] == digest(files["bin/relay"])
    if target == host:
        assert files["bin/relay"] == (app / "relay").read_bytes()
        desktop = app / "desktop"
        runner = []
    else:
        desktop = build / "desktop"
        subprocess.run([HERE / "desktop/build.sh", desktop], check=True, cwd=ROOT,
                       env=dict(env, OIL_TARGET=target))
        runner = [env["QEMU_AARCH64" if target == "linux-arm64" else "QEMU_X86_64"]]
    files["desktop"] = desktop.read_bytes()
    for executable in ("bin/relay", "desktop"):
        image = files[executable]
        assert image.startswith(b"\x7fELF\x02\x01")
        assert int.from_bytes(image[18:20], "little") == (62 if target == "linux-x64" else 183)
    for key in ("init.sh", "index.html", "crude-LICENSE.txt", "hd-LICENSE.txt"):
        files[key] = (app / key).read_bytes()
    for key in ("Server.Caddyfile", "Desktop.Caddyfile"):
        files[key] = (HERE / "deploy" / key).read_bytes()
    files["LICENSE"] = (ROOT / "LICENSE").read_bytes()
    files["dm-sans-LICENSE.txt"] = (ROOT / "site/dm-sans-LICENSE.txt").read_bytes()
    url = "https://github.com/nearbycoder/oil/tree/" + release["revision"] + "/bootstrap/examples/relay"
    files["README.md"] = (HERE / "START.md").read_bytes() + (
        f"\n[Source and controls]({url}) · [Deployment guide]({url}/deploy)\n").encode()
    files["release.json"] = encode(dict(release, target=target, serverPackage=receipt,
                                        desktopSha256=digest(files["desktop"])))
    files["SHA256SUMS"] = checksums(files)
    path = dest / (name + ".tar.gz")
    pack(path, name, files)
    before = exercise(path, build / name, files, runner)
    return dict(target=target, file=path.name, bytes=path.stat().st_size,
                sha256=digest(path.read_bytes()), previewSha256=before)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    dest = parser.parse_args().destination.resolve()
    host = HOSTS[platform.machine()]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    version = re.search(r'^version = "([^"]+)"', (ROOT / "Cargo.toml").read_text(), re.M)[1]
    release = dict(schema="oil.relay.v1", revision=revision, version=version,
                   crudeRevision=(HERE / "desktop/crude.rev").read_text().strip(), flags=["--checked"])
    # The Pages build may point Git at a temporary export. Resolve the
    # independent Crude checkout using its own object database.
    env = {k: v for k, v in os.environ.items() if k not in {
        "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "OIL_COMPILER", "OIL_TARGET", "RELAY_TEST_PEER"}}
    if not env.get("CRUDE_ROOT"):
        raise SystemExit("Set CRUDE_ROOT to a checkout containing the pinned revision")
    dest.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        app = work / "app"
        subprocess.run([HERE / "build.sh", app], cwd=ROOT, env=env, check=True)
        downloads = [bundle(t, host, work, app, dest, release, env) for t in HOSTS.values()]
    assert len({item["previewSha256"] for item in downloads}) == 1
    (dest / "manifest.json").write_bytes(encode(dict(release, downloads=downloads)))
    (dest / "SHA256SUMS").write_bytes(checksums({x["file"]: (dest / x["file"]).read_bytes()
                                                for x in downloads}))
    print("Verified both extracted Relay apps, native previews, live updates and restart")


if __name__ == "__main__":
    main()
