"""Exercise the installer, actual published commands and input invalidation offline."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import subprocess
import tempfile
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
BOX = ROOT / "tools/oilbox/oilbox"
# Independent recipes used for both Linux and Apple silicon by the Mac verifier.
SOURCES = runpy.run_path(str(ROOT / "targets/macos/tests/tools/verify.py"))["SOURCES"]


def run(*cmd, status=0, data=b"", cwd=ROOT, env=None):
    p = subprocess.run(cmd, cwd=cwd, input=data, capture_output=True, env=env, timeout=60)
    assert p.returncode == status, (cmd, p.returncode, p.stderr, p.stdout[:256])
    if status == 0:
        assert not p.stderr, (cmd, p.stderr)
    return p


def invoke(prefix, *args, box=BOX, error=None):
    # An inherited compiler, emulator, Bash startup file or scratch location
    # must never influence a build. Exercise relative paths from outside Oil.
    env = dict(os.environ, OIL_SEED="/missing", OIL_EMULATOR="/missing",
               TMPDIR="/missing", BASH_ENV="/missing")
    p = run(box, "--prefix", prefix.name, *args, cwd=prefix.parent, env=env,
            status=1 if error else 0)
    if error:
        assert not p.stdout and error in p.stderr and b"Traceback" not in p.stderr, p
    else:
        return json.loads(p.stdout)


def snapshot(directory):
    def identity(path):
        s = path.lstat()
        return s.st_ino, s.st_mtime_ns, s.st_ctime_ns, s.st_mode, s.st_size
    return {p: identity(p) for p in [directory, *directory.rglob("*")]}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def reference_build(name, host, target, image):
    seed = ROOT / "seeds" / f"oil-{host}"
    if name in SOURCES:
        flags = ["--target", target] if target.startswith("linux-") else []
        run(seed, "build", *SOURCES[name], "-o", image, *flags)
    else:
        run(ROOT / "tools" / name / "build.sh", image, target,
            env={"PATH": os.defpath, "TMPDIR": str(image.parent)})


def exercise(commands, tools, tmp, seed, target):
    def call(name, *args, **kwargs):
        return run(*commands[name], *args, **kwargs).stdout

    def report(name, *args, **kwargs):
        value = json.loads(call(name, *args, **kwargs))
        modes = tools[name].get("jsonProtocols", {})
        protocol = next((modes[arg] for arg in args if arg in modes), tools[name]["protocol"])
        assert value["schema"] == protocol
        return value

    assert tools["ofmt"]["jsonProtocols"] == {"--compact": "oil.compact.v1"}
    assert tools["oaddr"]["jsonProtocols"] == {
        "--neighbors": "oil.neighbors.v1", "--break": "oil.breakpoints.v1"}
    for name, row in tools.items():
        main = report("oindex", "--name", "main", f"tools/{name}/main.oil")
        assert sorted(main["declarations"][0]["effects"]) == row["needs"]
        if name != "olsp":
            help_text = call(name, "--help").decode()
            if name in {"oindex", "ofmt", "oaddr"}:
                assert set(row["capabilities"]) == set(re.findall(r"--[a-z-]+", help_text)), name
            else:
                assert all(flag in help_text for flag in row["capabilities"]), name

    index = report("oindex", "--refs", "cost", "smoke.oil")
    assert index["declarations"][0]["name"] == "main"
    deps = report("oindex", "--arguments", "--locals", "--deps", "main", "smoke.oil")
    cost, main = deps["declarations"]
    assert (cost["name"], cost["distance"], main["distance"]) == ("cost", 1, 0)
    assert main["calls"][0]["target"] == cost["id"] and main["calls"][0]["arguments"]
    assert main["locals"][0]["name"] == "total"
    rename = report("oindex", "--rename-position", "0", "1", "9", "quantity", "smoke.oil")
    assert rename == report("oindex", "--rename-at", "8", "quantity", "smoke.oil")
    assert rename["rename"]["name"] == "x"
    assert [edit["kind"] for edit in rename["rename"]["edits"]] == ["definition", "read"]
    fmt = report("ofmt", "--edits", data=b"fn answer()->u64{42}", status=1)
    assert fmt["changed"] and fmt["edits"]
    original = b"x //why\n + y"
    assert call("ofmt", "--compact", data=original) == b"x+y\n"
    compact = report("ofmt", "--compact", "--json", data=original)
    assert compact["tokens"] == [[0, 0, 1, 0, 1], [1, 9, 10, 1, 2], [2, 11, 12, 2, 3]]
    lint = report("olint", "--only", "self-comparison", data=b"fn f(x:u64)->bool{x==x}", status=1)
    assert lint["diagnostics"][0]["code"] == "self-comparison"
    docs = report("odoc", "--all", "--search", "cost", "smoke.oil")
    assert docs["functions"][0]["name"] == "cost"
    assert report("opack", "graph-locked", "tools/opack/example")["root"] == "hello"
    if "ocycle" in tools:
        invoice = Path("tools/ocycle/examples/invoice")
        sources = [invoice / name for name in ("main.oil", "totals.oil", "fees.oil")]
        pin = call("ocycle", "snapshot", *sources).decode().strip()
        failure = run(seed, "check", "--json", "--detail", sources[0], status=2)
        cycle = report("ocycle", "context", pin, *sources, data=failure.stdout)
        assert cycle["snapshot"] == pin and cycle["ok"] and cycle["backEdge"]
    if target.startswith("linux-"):
        # The checked-in Mac seed does not emit maps.
        side = tmp / "smoke.map"
        run(seed, "build", "--map", side, "smoke.oil", "-o", tmp / "smoke", "--target", target)
        image = ["--image", tmp / "smoke"]
        listing = call("oaddr", *image, "--functions", side)
        pc = next(row.split()[0] for row in listing.splitlines() if row.endswith(b"\tcost\tsmoke.oil:1:4"))
        pin = call("oaddr", *image, "--source", "smoke.oil", "--snapshot", side).decode().strip()
        trace = report("oaddr", *image, "--json", "--stack", "-", "--source", "smoke.oil",
                       "--expect", pin, side, data=b"pc " + pc + b"\n")
        assert trace["snapshot"] == pin and trace["frames"][0]["function"] == "cost"
        assert trace["frames"][0]["location"]["text"] == (ROOT / "smoke.oil").read_text().splitlines()[0]
        points = report("oaddr", *image, "--json", "--expect", pin, "--source", "smoke.oil",
                        "--break", "smoke.oil", "2:5", "--break", "smoke.oil", "1", side, status=1)
        hit, miss = points["breakpoints"]
        assert points["snapshot"] == pin and hit["status"] == "resolved" and hit["function"] == "cost"
        assert miss["status"] == "no-statement" and "address" not in miss
        nearby = report("oaddr", *image, "--json", "--neighbors", side, hit["address"])
        assert nearby["target"] == target
        current = nearby["frames"][0]["instructions"]["current"]
        assert current["address"] == hit["address"] and current["bytes"]
    if "olsp" in tools:
        body = b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"capabilities":{}}}'
        response = call("olsp", data=b"Content-Length: %d\r\n\r\n" % len(body) + body)
        header, payload = response.split(b"\r\n\r\n")
        assert header == b"Content-Length: %d" % len(payload)
        features = json.loads(payload)["result"]["capabilities"]
        for method in tools["olsp"]["capabilities"]:
            assert features[method.split("/")[1] + "Provider"]


def verify_images(first, catalog, tmp):
    host, tools = first["host"], first["tools"]
    assert catalog["schema"] == "oil.tools.catalog.v1"
    assert first["schema"] == "oil.tools.v1" and host == catalog["host"]
    expected = {"oaddr", "odoc", "ofmt", "oindex", "olint", "opack"}
    if host.startswith("linux-"):
        expected.update(("olsp", "ocycle"))
    assert set(tools) == set(catalog["tools"]) == expected
    seed = ROOT / "seeds" / f"oil-{host}"
    assert first["seed"] == {"path": f"seeds/oil-{host}", "sha256": digest(seed)}
    native = tmp / host
    native.mkdir()
    commands = {}
    for name, row in tools.items():
        fields = ("protocol", "capabilities", "needs", "jsonProtocols")
        assert catalog["tools"][name] == {key: row[key] for key in fields if key in row}
        commands[name] = row["command"]
        image, = map(Path, commands[name])
        assert image == Path(first["prefix"]) / "oilbox-v1" / row["version"] / name
        assert stat.S_IMODE(image.stat().st_mode) == 0o700 and digest(image) == row["sha256"]
        assert len(bytes.fromhex(row["version"])) == len(bytes.fromhex(row["sourceSha256"])) == 32
        if name in {"oindex", "ofmt", "olint", "odoc"}:
            assert row["inputs"] == SOURCES[name]
            flags = ["--target", host] if host.startswith("linux-") else []
            assert row["build"] == [first["seed"]["path"], "build", *SOURCES[name], "-o", name, *flags]
        else:
            assert row["build"] == [f"tools/{name}/build.sh", name, host]
        reference_build(name, host, host, native / name)
        assert image.read_bytes() == (native / name).read_bytes(), name
    exercise(commands, tools, native, seed, host)
    print(f"Verified {len(tools)} native {host} images, protocols and capabilities")

    if host.startswith("linux-"):
        target, variable = (("linux-arm64", "QEMU_AARCH64") if host == "linux-x64"
                            else ("linux-x64", "QEMU_X86_64"))
        emulator = os.environ.get(variable)
        if emulator:
            other = tmp / target
            other.mkdir()
            for name in tools:
                reference_build(name, host, target, other / name)
                commands[name] = [emulator, other / name]
            exercise(commands, tools, other, seed, target)
            print(f"Verified the same tool probes on {target} under {variable}")


def verify_changes(first, prefix, tmp):
    # Reuse the installation from a sparse disposable checkout. Only the
    # declared inputs are present. The real seed and checksums stay read-only.
    root = tmp / "fixture/bootstrap"
    box = root / "tools/oilbox/oilbox"
    box.parent.mkdir(parents=True)
    shutil.copy2(BOX, box)
    for entry in ("seeds", "SHA256SUMS"):
        (root / entry).symlink_to(ROOT / entry)
    tools = first["tools"]
    for path in set(p for row in tools.values() for p in row["inputs"]):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, root / path)

    def fixture(*args, **kwargs):
        return invoke(prefix, *args, box=box, **kwargs)

    saved = prefix / "manifest.json"
    before = snapshot(prefix)
    (root / "tools/ofmt/main.oil").touch()
    assert fixture("install") == fixture("manifest") == first
    assert snapshot(prefix) == before
    changes = [
        ("tools/oindex/scan.oil", {"oindex", "olint", "odoc", "olsp", "ocycle"}),
        ("lib/ascii.oil", {"opack", "olsp"}),
        ("tools/oaddr/build.sh", {"oaddr"}),
        ("tools/oaddr/stack.oil", {"oaddr"}),
    ]
    if "olsp" in tools:
        changes.extend((f"tools/olsp/{name}.oil", {"olsp"}) for name in ("prepare", "check-limits", "cycles"))
        changes.append(("tools/ocycle/trace.oil", {"ocycle"}))
        changes.append(("lib/json/navigation.oil", {"ocycle", "olsp"}))
    for path, affected in changes:
        source = root / path
        original = source.read_bytes()
        source.write_bytes(original + (b"\n// edit\n" if path.endswith(".oil") else b"\n# edit\n"))
        fixture("manifest", error=b"stale")
        assert json.loads(saved.read_bytes()) == first
        rebuilt = fixture("install")["tools"]
        for name, row in tools.items():
            current = rebuilt[name]
            if name in affected:
                assert current["sourceSha256"] != row["sourceSha256"]
                assert current["version"] != row["version"] and current["command"] != row["command"]
            else:
                assert current == row
            assert current["sha256"] == row["sha256"]
        source.write_bytes(original)
        assert fixture("install") == first

    # Change emitted bytes, then misplace an intact old image and its own
    # checksum in the new version directory. A plain image digest would pass.
    source = root / "tools/ofmt/main.oil"
    source.write_bytes(source.read_bytes().replace(b"Write formatted Oil", b"Fresh formatted Oil"))
    current = fixture("install")["tools"]["ofmt"]
    old_image = Path(tools["ofmt"]["command"][0])
    new_image = Path(current["command"][0])
    assert current["sha256"] != tools["ofmt"]["sha256"]
    assert b"Fresh formatted Oil" in run(new_image, "--help").stdout
    shutil.copyfile(old_image, new_image)
    shutil.copyfile(old_image.parent / "sha256", new_image.parent / "sha256")
    fixture("manifest", error=b"damaged")
    assert fixture("install")["tools"]["ofmt"] == current
    assert digest(new_image) == current["sha256"]
    shutil.copyfile(ROOT / "tools/ofmt/main.oil", source)
    assert fixture("install") == first

    source.write_bytes(b"fn broken(")
    fixture("install", error=b"ofmt build failed")
    assert json.loads(saved.read_bytes()) == first
    assert run(*tools["ofmt"]["command"], data=b"fn f()->unit{}").stdout
    assert not list(prefix.rglob(".build-*"))
    source.unlink()
    fixture("install", error=b"main.oil")

    # Model a seed refresh without writing any compiler or checksum file.
    driver = runpy.run_path(str(BOX))
    altered = dict(first["seed"], sha256="0" * 64)
    for name, row in tools.items():
        _, planned = driver["plan"](name, first["host"], altered)
        assert planned["version"] != row["version"]
        assert planned["sourceSha256"] == row["sourceSha256"]
    with patch.object(Path, "read_bytes", return_value=b"damaged"):
        try:
            driver["checked_seed"](first["host"])
        except ValueError as error:
            assert "SHA256SUMS" in str(error)
        else:
            raise AssertionError("accepted a mismatched seed")
    print("Verified input and seed invalidation, unchanged builds and failed builds")


def verify_prefix(tmp):
    prefix = tmp / 'private "Oil" $HOME λ'
    catalog = invoke(prefix, "list")
    invoke(prefix, "manifest", error=b"no installation")
    invoke(prefix, "install", "../ofmt", error=b"unknown or unavailable")
    assert not prefix.exists()
    prefix.mkdir()
    prefix.chmod(0o755)
    invoke(prefix, "install", error=b"private directory")
    prefix.chmod(0o700)
    saved = prefix / "manifest.json"
    saved.write_bytes(b"not yours")
    invoke(prefix, "install", error=b"unrelated manifest")
    assert saved.read_bytes() == b"not yours"
    saved.unlink()
    alias = tmp / "alias"
    alias.symlink_to(prefix)
    invoke(alias, "install", error=b"private directory")
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: invoke(prefix, "install"), range(3)))
    first = results[0]
    assert all(r == first for r in results)
    assert first["prefix"] == str(prefix) and first == json.loads(saved.read_bytes())
    before = snapshot(prefix)
    assert invoke(prefix, "manifest") == first == invoke(prefix, "install")
    assert snapshot(prefix) == before
    verify_images(first, catalog, tmp)

    one = invoke(prefix, "install", "ofmt")
    assert one["tools"] == {"ofmt": first["tools"]["ofmt"]}
    assert invoke(prefix, "manifest") == one
    assert invoke(prefix, "manifest", "olint")["tools"] == {"olint": first["tools"]["olint"]}
    assert invoke(prefix, "install") == first
    saved.write_text("{}")
    invoke(prefix, "manifest", error=b"invalid manifest")
    assert invoke(prefix, "install") == first
    altered = json.loads(saved.read_bytes())
    altered["tools"]["ofmt"]["command"] = ["/untrusted"]
    saved.write_text(json.dumps(altered))
    invoke(prefix, "manifest", error=b"damaged manifest")
    assert invoke(prefix, "install") == first
    shutil.rmtree(prefix / "oilbox-v1")
    assert invoke(prefix, "install") == first
    image = Path(first["tools"]["ofmt"]["command"][0])
    image.write_bytes(b"corrupt")
    invoke(prefix, "manifest", error=b"damaged")
    assert invoke(prefix, "install") == first
    assert digest(image) == first["tools"]["ofmt"]["sha256"]
    image.chmod(0o600)
    assert invoke(prefix, "install") == first and os.access(image, os.X_OK)
    image.unlink()
    image.symlink_to(saved)
    invoke(prefix, "install", error=b"regular file")
    image.unlink()
    assert invoke(prefix, "install") == first
    print("Verified private prefixes, concurrent installs, no-op lookup and repair")
    verify_changes(first, prefix, tmp)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        verify_prefix(Path(folder).resolve())
