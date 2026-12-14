"""Apple SDK commands embedded in omac. Python 3.9+, standard library only.

The project resolver and both compilers run inside the driver. This helper
only coordinates host tools and bundles their results in fresh directories.
"""
import argparse
import base64
import contextlib
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

TARGET = "macos-arm64"
CLANG_FLAGS = ["-arch", "arm64", "-mmacosx-version-min=13.0"]
XCRUN = "/usr/bin/xcrun"
CODESIGN = "/usr/bin/codesign"


class Error(Exception):
    pass


def require(ok, message):
    if not ok:
        raise Error(message)


def run(*args, **options):
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, **options)
    if result.returncode:
        message = (result.stderr or result.stdout).decode(errors="replace").strip()
        raise Error(f"{Path(args[0]).name} {args[1]} failed ({result.returncode})\n{message}")
    return result.stdout


def read(*args):
    return run(*args).decode().strip()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def key(*parts):
    return digest(json.dumps(parts, sort_keys=True, separators=(",", ":")).encode())


def identity(path):
    """Include the link destination as well as the installed file's identity."""
    path = Path(path)
    if not path.exists():
        return None
    st = path.stat()
    return [str(path.resolve()), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.lstat()
    require(path.is_dir() and not path.is_symlink() and st.st_uid == os.getuid()
            and not st.st_mode & 0o022, f"expected a private directory at {path}")
    return path


def new_path(path):
    require(not os.path.lexists(path), f"output already exists at {path}")
    require(path.parent.is_dir(), f"missing output directory {path.parent}")
    return path


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def load(path):
    try:
        if path.is_symlink():
            return {}
        value = json.loads(path.read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


class Build:
    def __init__(self, driver, options):
        self.driver = driver
        self.options = options
        cache = os.environ.get("OMAC_CACHE_DIR") or Path.home() / "Library/Caches/org.oillang.omac"
        self.cache = private_dir(Path(cache).absolute())
        self.times = {}
        self.hits = {}
        self.report = dict(schema="oil.mac.app.v1", target=TARGET, command=options.command,
                           driver=str(driver), driverSha256=digest(driver.read_bytes()),
                           milliseconds=self.times, cache=self.hits)

    @contextlib.contextmanager
    def timed(self, stage):
        start = time.perf_counter_ns()
        try:
            yield
        finally:
            self.times[stage] = round((time.perf_counter_ns() - start) / 1e6, 3)

    def cached(self, kind, fingerprint, output, produce):
        # Re-hash before using an entry. The cache is private and trusted.
        # A missing, truncated or half-published pair causes a rebuild.
        dst = self.cache / (kind + "-" + fingerprint)
        pin = dst.with_suffix(".json")
        self.hits[kind] = False
        if not self.options.fresh and dst.is_file() and not dst.is_symlink():
            raw = dst.read_bytes()
            if raw and load(pin) == {"key": fingerprint, "sha256": digest(raw)}:
                output.write_bytes(raw)
                self.hits[kind] = True
                return
        produce(output)
        raw = output.read_bytes()
        require(raw, f"empty {kind} output")
        atomic(dst, raw)
        atomic(pin, json.dumps({"key": fingerprint, "sha256": digest(raw)}).encode())

    def sdk(self):
        translated = read("/usr/sbin/sysctl", "-in", "sysctl.proc_translated") == "1"
        require(platform.system() == "Darwin" and platform.machine() == "arm64" and not translated,
                "use a native arm64 shell on Apple silicon (disable Rosetta)")
        selected = os.environ.get("DEVELOPER_DIR", "")
        marker = key(selected, os.environ.get("TOOLCHAINS"), os.environ.get("SDKROOT"),
                     identity("/var/db/xcode_select_link"), platform.release())
        db = self.cache / "sdk.json"
        saved = load(db)
        self.hits["sdk"] = False
        try:
            sdk = saved["sdk"]
            if (not self.options.fresh and saved["key"] == marker and
                    saved["sha256"] == key(marker, sdk, saved["stamps"])
                    and saved["stamps"] == sdk_stamps(sdk)):
                self.hits["sdk"] = True
                return sdk
        except (Error, KeyError, TypeError, ValueError, OSError):
            pass
        developer = read("/usr/bin/xcode-select", "-p")
        sdk = dict(developer=developer, xcode=Path(developer, "usr/bin/xcodebuild").is_file(),
                   path=read(XCRUN, "--sdk", "macosx", "--show-sdk-path"),
                   version=read(XCRUN, "--sdk", "macosx", "--show-sdk-version"),
                   build=read(XCRUN, "--sdk", "macosx", "--show-sdk-build-version"),
                   clang=read(XCRUN, "--sdk", "macosx", "--find", "clang"),
                   linker=read(XCRUN, "--sdk", "macosx", "--find", "ld"))
        require(int(sdk["version"].split(".")[0]) >= 13, "install a macOS 13 or newer SDK")
        stamps = sdk_stamps(sdk)
        atomic(db, json.dumps(dict(key=marker, sdk=sdk, stamps=stamps,
                                   sha256=key(marker, sdk, stamps))).encode())
        return sdk

    def tools(self):
        with self.timed("sdk"):
            self.toolchain = self.sdk()
            self.sdk_key = key(self.toolchain, sdk_stamps(self.toolchain))
        self.report["sdk"] = self.toolchain
        self.report["sdkSha256"] = self.sdk_key

    def doctor(self):
        self.tools()
        self.report.update(machine=platform.machine(), system=platform.mac_ver()[0],
                           translated=False, python=platform.python_version(),
                           cacheDirectory=str(self.cache))
        self.report["optionalTools"] = {
            name: subprocess.run([XCRUN, "--find", name], capture_output=True).returncode == 0
            for name in ("actool", "stapler", "notarytool")}
        if self.toolchain["xcode"]:
            self.report["xcodeVersion"] = read("/usr/bin/xcodebuild", "-version").splitlines()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.timed("new"):
                run(self.driver, "new", root / "Probe", "--template", "mac-app")
            with self.timed("compile"):
                run(self.driver, "object", root / "Probe", "--appkit", "--checked", "-o", root / "probe.o")
            self.link(root, root / "probe.o", root / "probe-bin", False, None)
            with self.timed("test"):
                self.report["tests"] = json.loads(run(self.driver, "test", root / "Probe", "--checked"))
            self.report["flags"] = ["--checked"]
        self.report["ok"] = True

    def link(self, work, obj, exe, release, framework):
        sdk = self.toolchain
        clang = [sdk["clang"], *CLANG_FLAGS, "-isysroot", sdk["path"]]
        compile_args = [*clang, "-fobjc-arc", "-Wall", "-Werror", "-Wundeclared-selector",
                        "-O2" if release else "-O0"]
        link_args = [*clang, "-framework", "AppKit", "-Wl,-dead_strip"]
        framework_id = None
        if framework:
            framework_id = tree_hash(framework / "Headers")
            compile_args.extend(["-DOMAC_SPARKLE=1", "-F", str(framework.parent)])
            link_args.extend(["-F", str(framework.parent), "-framework", "Sparkle",
                              "-Wl,-rpath,@executable_path/../Frameworks"])
        if self.options.command == "profile":
            compile_args.append("-DOMAC_PROBE=1")
        with self.timed("host"):
            host = run(self.driver, "runtime", "--appkit")
            fingerprint = key(digest(host), self.sdk_key, compile_args, framework_id)
            def compile_host(path):
                (work / "host.m").write_bytes(host)
                run(*compile_args, "-c", "host.m", "-o", path, cwd=work)
            self.cached("host", fingerprint, work / "host.o", compile_host)
        with self.timed("link"):
            run(*link_args, obj, work / "host.o", "-o", exe)


def sdk_stamps(sdk):
    root = Path(sdk["path"])
    paths = (sdk["clang"], sdk["linker"], root, root.parent, root / "SDKSettings.plist",
             root / "System/Library/Frameworks/AppKit.framework/Headers/AppKit.h")
    stamps = [identity(p) for p in paths]
    require(all(stamps), "incomplete macOS SDK, check xcode-select -p and DEVELOPER_DIR")
    return stamps


def tree_hash(root):
    return key([(p.relative_to(root).as_posix(), digest(p.read_bytes()))
                for p in sorted(root.rglob("*")) if p.is_file()])


def regular(path):
    require(path.is_file() and not path.is_symlink(), f"expected a regular file at {path}")
    return path.read_bytes()


def assets(root):
    require(root.is_dir() and not root.is_symlink(), f"expected a directory at {root}")
    for p in sorted(root.rglob("*")):
        require(not p.is_symlink(), f"symlink in bundle resources at {p}")
        if not p.is_dir():
            yield p.relative_to(root), regular(p)


def legacy_icon(icon, work, dst):
    # A Command Line Tools install has sips and iconutil, but no actool.
    # Flatten the starter's one SVG layer onto its vertical gradient.
    spec = json.loads(regular(icon / "icon.json"))
    try:
        first, last = spec["fill"]["linear-gradient"]
        group, = spec["groups"]
        layer, = group["layers"]
        name = layer["image-name"]
    except (KeyError, TypeError, ValueError):
        raise Error("custom Icon Composer assets need --composer or an AppIcon.icns")
    require(isinstance(name, str) and Path(name).name == name and name.endswith(".svg"),
            "expected a single SVG layer")
    svg = regular(icon / "Assets" / name).decode()
    require(svg.startswith("<svg ") and 'viewBox="0 0 1024 1024"' in svg,
            "fallback icon requires a 1024-square SVG or AppIcon.icns")

    def color(value):
        require(isinstance(value, str), "expected an sRGB background")
        space, _, rgba = value.partition(":")
        channels = [float(x) for x in rgba.split(",")]
        require(space == "srgb" and len(channels) == 4 and channels[3] == 1
                and all(0 <= c <= 1 for c in channels), "expected opaque sRGB background")
        return "#" + "".join(f"{round(c * 255):02x}" for c in channels[:3])

    fill = ('<defs><linearGradient id="omac" x1="0" x2="0" y1="0" y2="1">'
            f'<stop stop-color="{color(first)}"/><stop offset="1" stop-color="{color(last)}"/>'
            '</linearGradient></defs><rect x="100" y="100" width="824" height="824" rx="184" fill="url(#omac)"/>')
    source = work / "Icon.svg"
    source.write_text(svg.replace(">", ">" + fill, 1), encoding="utf-8")
    icons = work / "AppIcon.iconset"
    icons.mkdir()
    large = icons / "icon_512x512@2x.png"
    run("/usr/bin/sips", "-s", "format", "png", source, "--out", large)
    rendered = {1024: large}
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            path = icons / f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
            n = size * scale
            if n not in rendered:
                run("/usr/bin/sips", "-z", str(n), str(n), large, "--out", path)
                rendered[n] = path
            elif rendered[n] != path:
                shutil.copyfile(rendered[n], path)
    run("/usr/bin/iconutil", "-c", "icns", icons, "-o", dst)
    require(dst.read_bytes().startswith(b"icns"), "invalid iconutil output")


def resources(build, root, contents, work):
    product = root.name
    require(product and len(product.encode()) <= 128 and not product.startswith(".")
            and not any(ord(c) < 32 or c in ":/" for c in product), "invalid app directory name")
    info = plistlib.loads(regular(root / "Info.plist"))
    require(isinstance(info, dict), "expected a dictionary in Info.plist")
    suffix = re.sub("[^a-zA-Z0-9-]+", "-", product).strip("-") or "OilApp"
    for name in ("CFBundleExecutable", "CFBundleName", "CFBundleIdentifier"):
        value = info.get(name)
        require(isinstance(value, str), f"missing {name}")
        info[name] = value.replace("$(PRODUCT_NAME)", product).replace("$(PRODUCT_ID)", suffix)
    exe = info["CFBundleExecutable"]
    require(exe and not exe.startswith(".") and Path(exe).name == exe and
            not any(ord(c) < 32 or c == ":" for c in exe),
            "expected one executable name")
    require(re.fullmatch(r"[a-zA-Z0-9-]+(?:[.][a-zA-Z0-9-]+)+", info["CFBundleIdentifier"]),
            "invalid bundle identifier")
    require(info.get("CFBundlePackageType") == "APPL", "expected CFBundlePackageType APPL")
    require(all(isinstance(info.get(k), str) and info[k] for k in
                ("CFBundleVersion", "CFBundleShortVersionString")), "missing bundle version")
    minimum = info.get("LSMinimumSystemVersion")
    require(isinstance(minimum, str) and re.fullmatch(r"\d+(?:\.\d+){0,2}", minimum)
            and int(minimum.split(".")[0]) >= 13,
            "the AppKit runtime requires macOS 13 or newer")
    folder = contents / "Resources"
    folder.mkdir()
    if os.path.lexists(root / "Resources"):
        for name, data in assets(root / "Resources"):
            dst = folder / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            new_path(dst).write_bytes(data)
    license_file = root / "vendor/crude/LICENSE.txt"
    if (root / "vendor/crude/surface.oil").exists() or license_file.exists():
        new_path(folder / "Crude-LICENSE.txt").write_bytes(regular(license_file))
    icon = root / "AppIcon.icon"
    icns = new_path(folder / "AppIcon.icns")
    if build.options.composer:
        extra = work / "icon.plist"
        run(XCRUN, "actool", "--compile", folder, "--platform", "macosx", "--target-device", "mac",
            "--minimum-deployment-target", "13.0", "--app-icon", "AppIcon",
            "--output-partial-info-plist", extra, icon)
        info.update(plistlib.loads(extra.read_bytes()))
        require((folder / "Assets.car").exists(), "actool did not compile AppIcon.icon")
    elif os.path.lexists(root / "AppIcon.icns"):
        data = regular(root / "AppIcon.icns")
        require(data.startswith(b"icns"), "invalid AppIcon.icns")
        icns.write_bytes(data)
    elif icon.exists():
        pin = key(build.report["driverSha256"], build.sdk_key,
                  [(str(k), digest(v)) for k, v in assets(icon)])
        build.cached("icon", pin, icns, lambda dst: legacy_icon(icon, work, dst))
    else:
        require("CFBundleIconFile" not in info, "missing AppIcon.icon or AppIcon.icns")
    # Keep the developer's plist intact but avoid checking feeds or loading
    # update helpers while iterating on an instrumented or local build.
    if build.options.command != "bundle":
        for key_name in ("SUFeedURL", "SUPublicEDKey"):
            info.pop(key_name, None)
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    build.report.update(bundleIdentifier=info["CFBundleIdentifier"], version=info["CFBundleVersion"])
    return info


def sparkle(options, info, contents):
    if not options.sparkle:
        require(not any(k in info for k in ("SUFeedURL", "SUPublicEDKey")),
                "pass --sparkle Sparkle.framework for an app that declares an update feed")
        return None
    feed = info.get("SUFeedURL", "")
    public = info.get("SUPublicEDKey", "")
    url = urlsplit(feed) if isinstance(feed, str) else None
    try:
        valid_key = isinstance(public, str) and len(base64.b64decode(public, validate=True)) == 32
    except ValueError:
        valid_key = False
    require(url and url.scheme == "https" and url.hostname and url.username is None and
            url.password is None and url.path and not url.fragment and not re.search(r"\s", feed)
            and url.port != 0 and valid_key,
            "Sparkle requires an HTTPS SUFeedURL and a 32-byte base64 SUPublicEDKey in Info.plist")
    framework = Path(options.sparkle).resolve(strict=True)
    require(framework.name == "Sparkle.framework" and (framework / "Sparkle").is_file()
            and (framework / "Headers/Sparkle.h").is_file(),
            "expected the Sparkle 2 framework for macOS")
    run(CODESIGN, "--verify", "--deep", "--strict", framework)
    license_file = framework.parent / "LICENSE"
    notice = contents / "Resources/Sparkle-LICENSE.txt"
    if not notice.exists():
        require(license_file.is_file(), "include Sparkle's LICENSE beside the framework or in Resources/Sparkle-LICENSE.txt")
        notice.write_bytes(regular(license_file))
    dst = contents / "Frameworks/Sparkle.framework"
    run("/usr/bin/ditto", framework, dst)
    run(CODESIGN, "--verify", "--deep", "--strict", dst)
    return framework


def sign(path, identity, *, image=False):
    # Never use --deep for signing. Nested helpers can have their own
    # entitlements and must be signed before their enclosing framework.
    flags = ["--force", "--sign", identity]
    if identity == "-":
        flags += ["--timestamp=none"]
    else:
        flags += ["--timestamp"]
        if not image:
            flags += ["--options", "runtime"]
    if not image:
        frameworks = path / "Contents/Frameworks"
        if frameworks.exists():
            nested = sorted(frameworks.rglob("*"), key=lambda p: -len(p.parts))
            for nested_path in nested:
                if nested_path.is_symlink():
                    continue
                if nested_path.name == "Autoupdate" or nested_path.suffix in (".app", ".xpc", ".framework"):
                    run(CODESIGN, *flags, "--preserve-metadata=identifier,entitlements", nested_path)
    run(CODESIGN, *flags, path)
    run(CODESIGN, "--verify", "--strict", *([] if image else ["--deep"]), path)


def notarize(build, path, work, kind):
    archive = path
    if kind == "app":
        archive = work / "Submission.zip"
        run("/usr/bin/ditto", "-c", "-k", "--keepParent", path, archive)
    with build.timed(kind + "AppleWait"):
        reply = json.loads(run(XCRUN, "notarytool", "submit", archive, "--keychain-profile",
                               build.options.notary_profile, "--wait", "--output-format", "json"))
        require(reply.get("status") == "Accepted",
                f"notarization failed for submission {reply.get('id')}, inspect notarytool log")
        build.report[kind + "Submission"] = reply["id"]
    with build.timed(kind + "Staple"):
        run(XCRUN, "stapler", "staple", path)
        run(XCRUN, "stapler", "validate", path)
        if kind == "app":
            run("/usr/sbin/spctl", "--assess", "--type", "execute", path)
        else:
            run("/usr/sbin/spctl", "--assess", "--type", "open",
                "--context", "context:primary-signature", path)


def disk_image(app, work):
    folder = work / "volume"
    folder.mkdir()
    run("/usr/bin/ditto", app, folder / app.name)
    (folder / "Applications").symlink_to("/Applications")
    image = work / "Installer.dmg"
    run("/usr/bin/hdiutil", "create", "-quiet", "-volname", app.stem, "-srcfolder", folder,
        "-fs", "HFS+", "-format", "UDZO", image)
    run("/usr/bin/hdiutil", "verify", "-quiet", image)
    return image


def assemble(build, root, work, app):
    options = build.options
    driver = build.driver
    flags = ["--checked"]
    build.report.update(flags=flags, release=options.release)
    pins = {k: regular(root / k) for k in ("Oil.lock", "App.lock")}
    build.report["locks"] = {k: digest(v) for k, v in pins.items()}
    with build.timed("test"):
        tests = json.loads(run(driver, "test", root, *flags))
        require(tests.get("ok") and tests.get("passed"), "expected passing model tests")
        build.report["tests"] = tests
    with build.timed("check"):
        run(driver, "check", root, "--appkit", *flags)
    obj = work / "program.o"
    with build.timed("compile"):
        run(driver, "object", root, "--appkit", *flags, "-o", obj)
    require(all(regular(root / k) == v for k, v in pins.items()), "lock changed during build")
    build.report["objectSha256"] = digest(obj.read_bytes())
    contents = app / "Contents"
    binaries = contents / "MacOS"
    binaries.mkdir(parents=True)
    with build.timed("resources"):
        info = resources(build, root, contents, work)
        framework = sparkle(options, info, contents)
        build.report["updates"] = bool(framework)
    exe = binaries / info["CFBundleExecutable"]
    build.link(work, obj, exe, options.release, framework)
    with build.timed("sign"):
        sign(app, options.identity)
    build.report.update(executable=exe.name, signing="adhoc" if options.identity == "-" else "Developer ID",
                        executableSha256=digest(exe.read_bytes()), executableBytes=exe.stat().st_size)
    if options.notary_profile:
        notarize(build, app, work, "app")


def produce(build):
    options = build.options
    root = Path(options.directory).resolve(strict=True)
    require(root.is_dir(), "expected an app project directory")
    if options.output:
        output = Path(options.output).absolute()
        require(output.suffix == ".app", "specify a fresh .app path")
    else:
        parent = private_dir(root / ".build")
        run_dir = Path(tempfile.mkdtemp(prefix=options.command + "-", dir=parent))
        output = run_dir / (root.name + ".app")
    new_path(output)
    if options.dmg:
        image = new_path(output.with_suffix(".dmg"))
    build.tools()
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".omac-") as tmp:
        work = Path(tmp)
        app = work / output.name
        assemble(build, root, work, app)
        if options.dmg:
            with build.timed("diskImage"):
                dmg = disk_image(app, work)
            if options.identity != "-":
                with build.timed("diskSign"):
                    sign(dmg, options.identity, image=True)
            if options.notary_profile:
                notarize(build, dmg, work, "dmg")
            build.report["diskImage"] = str(image)
            build.report["diskImageSha256"] = digest(dmg.read_bytes())
        app.rename(new_path(output))
        if options.dmg:
            dmg.rename(new_path(image))
    build.report.update(app=str(output), ok=True)
    return output / "Contents/MacOS" / build.report["executable"]


def profile(exe, options):
    with contextlib.ExitStack() as stack:
        reader, writer = os.pipe()
        incoming = stack.enter_context(os.fdopen(reader, "rb", buffering=0))
        outgoing = stack.enter_context(os.fdopen(writer, "wb", buffering=0))
        log = stack.enter_context(tempfile.TemporaryFile())
        env = dict(os.environ, OMAC_PROFILE_FD=str(writer), OMAC_PROFILE_BUTTON=str(options.press),
                   OMAC_PROFILE_SECONDS=str(options.seconds))
        start = time.perf_counter_ns()
        with subprocess.Popen([exe], env=env, pass_fds=(writer,), stdout=log, stderr=log) as child:
            outgoing.close()
            try:
                ready = select.select([incoming], [], [], 30)[0]
                require(ready, "timeout waiting for first AppKit display")
                marker = incoming.read(1)
                elapsed = (time.perf_counter_ns() - start) / 1e6
                child.wait(timeout=options.seconds * 2 + 15)
                if marker != b"R" or child.returncode != 0:
                    log.seek(0)
                    raise Error("profile failed\n" + log.read(4096).decode(errors="replace"))
                result = json.loads(incoming.read(4096))
                result["launchToDisplayMs"] = round(elapsed, 3)
                return result
            finally:
                if child.poll() is None:
                    child.kill()


def arguments(argv):
    parser = argparse.ArgumentParser(prog="omac", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("doctor", "dev", "bundle", "profile"):
        cmd = commands.add_parser(name, allow_abbrev=False)
        cmd.add_argument("--json", action="store_true", help="print the build and timings as JSON")
        cmd.add_argument("--fresh", action="store_true", help="bypass SDK, host and icon cache reads")
        if name == "doctor":
            continue
        cmd.add_argument("directory", metavar="DIR")
        cmd.add_argument("--checked", action="store_true", help="always enabled for SDK commands")
        cmd.add_argument("-o", dest="output", metavar="NEW.app")
        cmd.set_defaults(dmg=False, identity="-", notary_profile=None, sparkle=None, release=False)
        cmd.add_argument("--composer", action="store_true", help="use Xcode actool for AppIcon.icon")
        if name == "bundle":
            cmd.add_argument("--release", action="store_true", help="optimize the SDK runtime")
            cmd.add_argument("--dmg", action="store_true", help="also build a drag-to-Applications disk image")
            cmd.add_argument("--identity", metavar="NAME", help="Developer ID Application identity in Keychain")
            cmd.add_argument("--notary-profile", metavar="NAME", help="submit with this Keychain profile, wait and staple")
            cmd.add_argument("--sparkle", metavar="PATH", help="embed a verified Sparkle.framework")
        if name == "profile":
            cmd.set_defaults(release=True)
            cmd.add_argument("--press", type=int, default=0, metavar="BUTTON")
            cmd.add_argument("--seconds", type=int, default=2, choices=range(1, 61), metavar="1..60")
    options = parser.parse_args(argv)
    if options.command == "bundle":
        require(options.sparkle is None or options.sparkle.strip(), "expected a Sparkle.framework path")
        if options.identity != "-":
            require(options.release and options.identity.startswith("Developer ID Application: "),
                    "use --release and the full Developer ID Application identity")
        if options.notary_profile is not None:
            require(options.notary_profile.strip() and options.identity != "-",
                    "--notary-profile requires a Keychain profile and --identity")
    if options.command == "profile":
        require(0 <= options.press < 2**64, "invalid button ID")
    return options


def display(report):
    if report["command"] == "doctor":
        sdk = report["sdk"]
        print(f"Apple silicon · arm64 · macOS {report['system']} · Rosetta off")
        print(f"macOS SDK {sdk['version']} · " + ("Xcode" if sdk["xcode"] else "Command Line Tools"))
        print(sdk["path"])
        print(f"omac SHA-256 {report['driverSha256']}")
        print("Checked the model tests and linked an AppKit program.")
        if not report["optionalTools"]["actool"]:
            print("AppIcon.icon will use the bundled fallback. Custom Icon Composer builds need Xcode.")
    else:
        print(f"{report['tests']['passed']} model tests passed · {report['signing']}")
        print(report["app"])
        if "diskImage" in report:
            print(report["diskImage"])
    print("  ".join(f"{k} {v:g} ms" for k, v in report["milliseconds"].items()))
    if "profile" in report:
        print(json.dumps(report["profile"], indent=2))


def main():
    start = time.perf_counter_ns()
    driver_name = sys.argv[1]
    if "/" not in driver_name:
        driver_name = shutil.which(driver_name)
    require(driver_name, "cannot find omac, invoke it by its full path")
    options = arguments(sys.argv[2:])
    build = Build(Path(driver_name).resolve(strict=True), options)
    if options.command == "doctor":
        build.doctor()
    else:
        exe = produce(build)
    build.times["totalBuild"] = round((time.perf_counter_ns() - start) / 1e6, 3)
    if options.command == "profile":
        build.report["profile"] = profile(exe, options)
    if options.json:
        print(json.dumps(build.report, sort_keys=True))
    else:
        display(build.report)
    if options.command == "dev":
        sys.stdout.flush()
        os.execv(exe, [str(exe)])


if __name__ == "__main__":
    try:
        main()
    except (Error, OSError, ValueError, plistlib.InvalidFileException, subprocess.TimeoutExpired) as exc:
        print(f"omac: {exc}", file=sys.stderr)
        sys.exit(2)
