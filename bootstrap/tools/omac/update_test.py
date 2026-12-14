"""Run a local, disposable Sparkle 2 upgrade with an ephemeral Ed25519 key."""
import base64
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from app import sign
from app_tests import FIXTURES, expect, run


@contextmanager
def local_feed(archive):
    # Sparkle requires HTTP(S) for both requests. Expose only the two
    # fixture byte streams on an ephemeral IPv4 loopback port.
    files = {"/Ticker.zip": ("application/zip", archive.read_bytes())}
    requests = set()

    class Download(BaseHTTPRequestHandler):
        def do_GET(self):
            name = urlsplit(self.path).path
            if name not in files:
                self.send_error(404)
                return
            requests.add(name)
            kind, data = files[name]
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Download) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", files
            expect(requests, set(files))
        finally:
            server.shutdown()
            thread.join()


def upgrade(driver, runtime, package, root):
    # Test a distribution from upstream, supplied by the caller. The driver
    # itself never fetches a framework, obtains a key or publishes an appcast.
    package = package.resolve(strict=True)
    framework = package / "Sparkle.framework"
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", framework)
    source = root / "Ticker"
    run(driver, "new", source, "--template", "mac-app")
    cache = root / "cache"
    env = dict(os.environ, OMAC_CACHE_DIR=str(cache))
    plist = source / "Info.plist"
    info = plistlib.loads(plist.read_bytes())
    identifier = "org.oillang.omactest." + uuid.uuid4().hex
    info.update(CFBundleIdentifier=identifier, SUEnableAutomaticChecks=False,
                SUVerifyUpdateBeforeExtraction=True, SUFeedURL="https://example.invalid/feed.xml")
    args = ["bundle", source, "--release", "--sparkle", framework, "-o"]
    old = root / "installed/Ticker.app"
    new = root / "build/Ticker.app"
    old.parent.mkdir()
    new.parent.mkdir()
    program = root / "key"
    run("/usr/bin/xcrun", "swiftc", "-module-cache-path", cache / "swift",
        FIXTURES / "key.swift", "-o", program, timeout=180)
    archive = root / "Ticker.zip"
    with subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as key:
        try:
            public = key.stdout.readline().strip()
            expect(len(base64.b64decode(public, validate=True)), 32)
            info.update(SUPublicEDKey=public)
            plist.write_bytes(plistlib.dumps(info))
            run(driver, *args, old, env=env)
            # Keep the distributed runtime in the new app. It exits on first
            # launch, leaving no test window or timers running on the Mac.
            info.update(CFBundleVersion="2", CFBundleShortVersionString="1.1")
            plist.write_bytes(plistlib.dumps(info))
            window = source / "mac/window.oil"
            window.write_text(window.read_text().replace("if kind == 1 {", "if kind == 1 { process_exit(0);"))
            (source / "App.lock").write_bytes(run(driver, "lock", source, "--appkit").stdout)
            run(driver, *args, new, env=env)
            run("/usr/bin/ditto", "-c", "-k", "--keepParent", new, archive)
            signature = key.communicate(str(archive) + "\n", timeout=10)[0].strip()
            expect(key.returncode, 0)
            expect(len(base64.b64decode(signature, validate=True)), 64)
        finally:
            if key.poll() is None:
                key.kill()
    # Only the old throwaway app replaces the updater's interactive UI.
    host = root / "host.m"
    host.write_bytes(runtime + (FIXTURES / "update.m").read_bytes())
    obj = root / "old.o"
    window.write_bytes((HERE / "mac-app/mac/window.oil").read_bytes())
    (source / "App.lock").write_bytes(run(driver, "lock", source, "--appkit").stdout)
    run(driver, "object", source, "--appkit", "--checked", "-o", obj)
    exe = old / "Contents/MacOS/Ticker"
    run("/usr/bin/xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=13.0",
        "-fobjc-arc", "-Wall", "-Werror", "-DOMAC_PROBE=1", "-DOMAC_CUSTOM_PROBE=1",
        host, obj, "-framework", "AppKit", "-F", package, "-framework", "Sparkle",
        "-Wl,-rpath,@executable_path/../Frameworks", "-o", root / "old")
    os.replace(root / "old", exe)
    sign(old, "-")
    with local_feed(archive) as (origin, files):
        feed = f'''<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle" version="2.0">
<channel><title>Disposable timer</title>
<sparkle:bundleIdentifier>{identifier}</sparkle:bundleIdentifier>
<item><title>Version 2</title>
<sparkle:version>2</sparkle:version><sparkle:shortVersionString>1.1</sparkle:shortVersionString>
<sparkle:minimumSystemVersion>13.0</sparkle:minimumSystemVersion>
<enclosure url="{origin}/Ticker.zip" type="application/octet-stream"
 length="{archive.stat().st_size}" sparkle:edSignature="{signature}"/>
</item></channel></rss>'''
        files["/feed.xml"] = ("application/rss+xml", feed.encode())
        result = run(exe, env=dict(env, OMAC_TEST_FEED=origin + "/feed.xml"), timeout=90)
    expect(result.stdout, b"found\ninstall\n")
    # Sparkle finishes the replacement after the launching app exits.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if plistlib.loads((old / "Contents/Info.plist").read_bytes())["CFBundleVersion"] == "2":
                break
        except FileNotFoundError:
            pass
        time.sleep(.1)
    else:
        raise AssertionError("Sparkle did not replace the disposable application")
    run("/usr/bin/codesign", "--verify", "--strict", "--deep", old)
    expect(hashlib.sha256(exe.read_bytes()).digest(),
           hashlib.sha256((new / "Contents/MacOS/Ticker").read_bytes()).digest())
    run(exe, timeout=20)
    print("Upgraded a disposable app from build 1 to 2 with Sparkle and an ephemeral key")


if __name__ == "__main__":
    driver, package = map(Path, sys.argv[1:])
    with tempfile.TemporaryDirectory() as tmp:
        upgrade(driver.resolve(), run(driver, "runtime", "--appkit").stdout, package, Path(tmp).resolve())
