"""Inspect emitted object bytes independently and exercise the SDK on a Mac."""
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "mac-app"
APPKIT = HERE.parents[1] / "targets/macos/appkit"
FIXTURES = APPKIT / "tests"
CONTROL = "native window"
CRUDE = "Crude window"
IMPORTS = ("run window label button text clock enable focus place frame scale timer canvas pixels close "
           "panel status attach show visible field input_size input slider value set_value keep_alive").split()
CALLBACK = "fn mac_event(e:u64,c:u64,x:i64,y:i64,m:u64)->unit needs{native}{}"
MAIN = 'fn main()->unit needs{native}{mac_window("Oil",320,200)}'


def expect(got, expected):
    if got != expected:
        raise AssertionError((str(got)[:512], str(expected)[:512]))


def inspect(image, app, pixels=False):
    """Read the four load commands, both sections, the nlists and fixups."""
    def words(offset, n):
        return struct.unpack_from(f"<{n}I", image, offset)

    expect(words(0, 8), (0xfeedfacf, 0x100000c, 0, 1, 4, 360, 0, 0))
    expect(words(32, 2), (0x19, 232))
    text = struct.unpack_from("<16s16sQQ8I", image, 104)
    data = struct.unpack_from("<16s16sQQ8I", image, 184)
    expect([s.rstrip(b"\0") for s in text[:2] + data[:2]], [b"__text", b"__TEXT", b"__bss", b"__DATA"])
    size, off, count = text[3], text[6], text[7]
    expect(text[2:6], (0, size, 1024, 4))
    expect(text[8:], (0x400, 0, 0, 0))
    expect((size % 16, off), (0, 1024 + size))
    bss = 0x2c00040 + (0x4000000 if pixels else 0)
    expect(data[2:], (size, bss, 0, 4, 0, 0, 1, 0, 0, 0))
    expect(struct.unpack_from("<4Q", image, 56), (0, size + bss, 1024, size))
    expect(words(264, 6), (0x32, 24, 1, 13 << 16, 0, 0))
    defined = 3 if app else 2
    names = ["_oil_workspace", "_main"]
    if app:
        names.extend("_oil_mac_v1_" + name for name in ["event", *IMPORTS])
    total = len(names)
    symbols = off + count * 8
    strings = symbols + total * 16
    expect(words(288, 6), (2, 24, symbols, total, strings, len(image) - strings))
    expect(words(312, 20), (11, 80, 0, 1, 1, defined - 1, defined, total - defined) + (0,) * 12)
    expect(image[392:1024], bytes(1024 - 392))
    expect(image[strings:].rstrip(b"\0").split(b"\0"), [b""] + [s.encode() for s in names])
    for index, name in enumerate(names):
        key, kind, sect, desc, addr = struct.unpack_from("<IBBHQ", image, symbols + index * 16)
        expect(image[strings + key:].split(b"\0", 1)[0], name.encode())
        if index == 0:
            expect((kind, sect, desc, addr), (14, 2, 0, size))
        elif index < defined:
            expect((kind, sect, desc, addr % 4, addr < size), (15, 1, 0, 0, True))
            expect(addr == 0, index == 1)
        else:
            expect((kind, sect, desc, addr), (1, 0, 0, 0))
    previous = size
    branches, pages, low = [], [], []
    for i in range(count):
        address, flags = words(off + i * 8, 2)
        expect((address < previous, address % 4), (True, 0))
        previous = address
        symbol, tag = flags & 0xffffff, flags >> 24
        instruction, = words(1024 + address, 1)
        if tag == 0x2d:
            expect(defined <= symbol < total, True)
            name = names[symbol][len("_oil_mac_v1_"):]
            branches.append(name)
            # Only functions with a return conversion require BL.
            convert = ("pixels", "frame", "scale", "focus", "visible")
            expect(instruction, 0x94000000 if name in convert else 0x14000000)
        elif tag == 0x3d:
            expect((symbol, instruction), (0, 0x90000018))  # adrp x24, page
            pages.append(address)
        else:
            expect((tag, symbol, instruction), (0x4c, 0, 0x91000318))  # add x24, x24, #lo12
            low.append(address)
    expect(len(pages), 2 if app else 1)
    expect(low, [i + 4 for i in pages])
    expect(sorted(branches), sorted(IMPORTS + ["frame"] * 3) if app else [])


def lock(root, names):
    return b"".join(hashlib.sha256((root / name).read_bytes()).hexdigest().encode() +
                    b"  " + name.encode() + b"\n" for name in names)


def starter(driver, crude, menu):
    base = driver.folder
    root = base / ((CRUDE if crude else CONTROL) + (" with menu" if menu else ""))
    args = ["new", root, "--template", "mac-app"] + (["--crude"] if crude else [])
    if menu:
        args.append("--menu-bar")
    expect(driver.run(*args), b"")
    driver.run(*args, status=2, error=b"fresh directory")
    core = ["Oil.pack", "src/timer.oil", "src/main.oil"]
    gui = ["App.pack"] + (["vendor/crude/surface.oil"] if crude else []) + [
        "src/timer.oil", "mac/progress.oil", "mac/accessories.oil", "mac/window.oil"]
    files = set(core + gui + ["Info.plist", "AppIcon.icon/icon.json", "AppIcon.icon/Assets/Dial.svg",
                              "START.md", ".gitignore", ".gitattributes"])
    if crude:
        files.add("vendor/crude/LICENSE.txt")
    expect({p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()},
           files | {"Oil.lock", "App.lock"})
    for name in files:
        original = name.lstrip(".").replace("vendor/", "")
        if crude and name in ("App.pack", "mac/progress.oil"):
            original = "crude/" + Path(name).name
        if menu and name == "mac/accessories.oil":
            original = "menu.oil"
        expect((root / name).read_bytes(), (TEMPLATE / original).read_bytes())
    for names, flags in [(core, []), (gui, ["--appkit"])]:
        expected = lock(root, names)
        expect(driver.run("lock", root, *flags), expected)
        expect((root / names[0]).with_suffix(".lock").read_bytes(), expected)
        report = json.loads(driver.run("check", root, *flags, "--checked"))
        expect(report["ok"], True)
        output = base / (root.name + ("-gui.o" if flags else "-core.o"))
        command = ["object", root, *flags, "--checked", "-o", output]
        expect(driver.run(*command), b"")
        image = output.read_bytes()
        inspect(image, bool(flags))
        if flags:
            expect(report["imageBytes"], len(image))
        driver.run(*command, status=2)
        expect(output.read_bytes(), image)
    driver.suite(root, 3)
    if not driver.cross:
        expect(driver.run("run", root, "--checked"), b"1498\n")
    # A platform-only change must leave the portable lock usable.
    source = root / "mac/window.oil"
    old = source.read_bytes()
    source.write_bytes(old + b"\n")
    driver.run("check", root, "--checked")
    missing = base / "missing.o"
    driver.run("object", root, "--appkit", "-o", missing, status=2, error=b"App.lock mismatch: mac/window.oil")
    expect(missing.exists(), False)
    source.write_bytes(old)
    source = root / "src/timer.oil"
    old = source.read_bytes()
    source.write_bytes(old + b"\n")
    driver.run("check", root, status=2, error=b"Oil.lock mismatch: src/timer.oil")
    driver.run("check", root, "--appkit", status=2, error=b"App.lock mismatch: src/timer.oil")
    source.write_bytes(old)


def interface(driver):
    folder = driver.folder
    root = folder / "interface"
    root.mkdir()
    pack = root / "App.pack"
    pack.write_text("root test\npackage test\n  source main.oil\n")
    source = root / "main.oil"

    def write(contents):
        source.write_text(contents, encoding="utf-8")
        (root / "App.lock").write_bytes(driver.run("lock", root, "--appkit"))

    write((FIXTURES / "abi.oil").read_text())
    expected = folder / "abi.o"
    driver.run("object", root, "--appkit", "--checked", "-o", expected)
    inspect(expected.read_bytes(), True)
    output = folder / "missing.o"
    failure = "expected public mac_event(u64, u64, i64, i64, u64) -> unit needs { native }"
    wrong = ["", "private " + CALLBACK, CALLBACK.replace("native", "stdout"),
             CALLBACK.replace("e:u64", "e:u8"), CALLBACK.replace("x:i64", "x:i32"),
             CALLBACK.replace("x:i64", "x:u64"), CALLBACK.replace("m:u64", "m:u64[1..=3]"),
             CALLBACK.replace("y:i64", "y:i64[0..=20]"), CALLBACK.replace(",m:u64", ""),
             CALLBACK.replace("unit needs{native}{}", "u64 needs{native}{7}")]
    for code, error in [*((case, failure) for case in wrong),
                        (CALLBACK.replace("native", "native,fs"), "declare mac_event effects on main"),
                        (CALLBACK.replace("needs{native}{}", "{mac_timer(10)}"), "missing effect"),
                        (CALLBACK.replace("{}", "{mac_place(1,false,-1,2,3)}"), "expected i64 argument"),
                        (CALLBACK.replace("{}", "{let t:u64=mac_width(1);}"), "binding type mismatch"),
                        (CALLBACK.replace("{}", '{mac_button(2,"start")}'), "invalid arguments"),
                        (CALLBACK.replace("{}", "{mac_show(1,2)}"), "invalid arguments"),
                        (CALLBACK.replace("{}", "{let s:u64=mac_input(12);}"), "binding type mismatch"),
                        (CALLBACK.replace("{}", "{objc_msgSend()}"), "unknown function")]:
        write(code + "\n" + MAIN)
        for verb in ("check", "object"):
            out = ["-o", output] if verb == "object" else []
            response = driver.run(verb, root, "--appkit", "--checked", *out, status=2)
            issue = json.loads(response)["diagnostics"][0]
            expect((issue["message"], issue["file"]), (error, "main.oil"))
            expect(output.exists(), False)
    # Plain projects still have the exact original set of builtins.
    (root / "Oil.pack").write_bytes(pack.read_bytes())
    write(CALLBACK + "\n" + MAIN)
    driver.relock(root, ["main.oil"])
    report = json.loads(driver.run("check", root, status=2))
    expect(report["diagnostics"][0]["message"], "unknown function")
    # A later private function with the same spelling cannot replace the
    # public callback. A later private declaration alone cannot export it.
    old_manifest = pack.read_text()
    pack.write_text(old_manifest + "  source other.oil\n")
    (root / "other.oil").write_text("private " + CALLBACK)
    write(CALLBACK + "\n" + MAIN)
    duplicate = json.loads(driver.run("check", root, "--appkit", "--checked", status=2))
    expect(duplicate["diagnostics"][0]["message"], "duplicate function")
    write(MAIN)
    diagnostic = json.loads(driver.run("check", root, "--appkit", "--checked", status=2))
    expect(diagnostic["diagnostics"][0]["message"], failure)
    pack.write_text(old_manifest)
    source.write_text("fn main()->unit needs{native}{let saved=pixel_store(16777215,42);}")
    driver.relock(root, ["main.oil"])
    driver.run("object", root, "--checked", "-o", folder / "pixels.o")
    inspect((folder / "pixels.o").read_bytes(), False, pixels=True)
    if driver.cross:
        for command in ("dev", "doctor", "bundle", "profile"):
            driver.run(command, status=2, error=b"SDK commands require Apple silicon")


def verify_objects(driver):
    for crude in (False, True):
        for menu in (False, True):
            starter(driver, crude, menu)
    interface(driver)
    runtime = driver.run("runtime", "--appkit")
    sys.path.insert(0, str(APPKIT))
    import bindings
    api = json.loads(driver.run("api", "--appkit"))
    expect((api["schema"], api["target"]), ("oil.mac.api.v1", "macos-arm64"))
    expect(api["events"], dict(launch=1, button=2, timer=3, resize=4, active=5, inactive=6,
                              quit=7, canvas=8, submit=9, slider=10, sleep=11, wake=12))
    signatures = {fn["name"]: (fn["parameters"], fn["returns"]) for fn in api["functions"]}
    expect(len(signatures), len(IMPORTS) + 2)
    expect(signatures["mac_panel"], (["u64", "bytes", "i64", "i64"], "unit"))
    expect(signatures["mac_input"], (["u64"], "bytes"))
    expect(signatures["mac_pixels"], (["u64"] * 4, "bool"))
    expect(api["callback"]["parameters"], ["u64", "u64", "i64", "i64", "u64"])
    expect(runtime, bindings.header().encode() + (APPKIT / "runtime.m").read_bytes() +
           (APPKIT / "profile.m").read_bytes())
    for args in (["object", "."], ["check", ".", "--crude"], ["build", ".", "--appkit", "-o", "app"],
                 ["new", "project", "--template", "peek", "--crude"],
                 ["new", "project", "--template", "mac-app", "--menu-bar", "--menu-bar"],
                 ["new", "project", "--template", "mac-app", "--what"], ["runtime"], ["api"]):
        driver.run(*args, status=2, error=b"usage")
    if driver.cross or platform.system() == "Darwin":
        verify_launcher(driver)
        verify_signing_plan(driver)
    if platform.system() == "Darwin":
        verify_sdk(driver, runtime, bindings.header().encode())
        verify_package(driver)
        if os.environ.get("OMAC_TEST_SPARKLE"):
            from update_test import upgrade
            scratch = driver.folder / "update"
            scratch.mkdir()
            upgrade(driver.program, runtime, Path(os.environ["OMAC_TEST_SPARKLE"]), scratch)


def run(*args, status=0, env=None, timeout=60):
    proc = subprocess.run(args, env=env, capture_output=True, timeout=timeout)
    if proc.returncode != status:
        raise AssertionError((args, proc.returncode, proc.stdout[:512], proc.stderr[:1500]))
    return proc


def verify_sdk(driver, runtime, header):
    base = driver.folder
    clang = ["/usr/bin/xcrun", "--sdk", "macosx", "clang", "-arch", "arm64",
             "-mmacosx-version-min=13.0", "-Wall", "-Werror", "-Wundeclared-selector",
             "-O2", "-fobjc-arc"]
    link = ["-Wl,-dead_strip", "-framework", "AppKit"]
    cli = base / "direct"
    run(*clang, base / (CONTROL + "-core.o"), *link, "-o", cli)
    expect(run(cli).stdout, b"1498\n")
    abi = base / "abi"
    host = base / "abi.m"
    host.write_bytes(header + (FIXTURES / "abi.m").read_bytes())
    run(*clang, host, base / "abi.o", *link, "-o", abi)
    env = dict(os.environ, OIL_TEST_VALUE="env ok")
    expect(run(abi, "first arg", env=env).stdout,
           b"-9223372036854775808\n9223372036854775807\nfirst arg\nenv ok\n18446744073709551615\nABI passed\n")
    run(abi, status=37, env=dict(env, TEST_EXIT="1"))
    run(abi, status=2, env=dict(env, TEST_FAULT="1"))
    # Drift on either side of the C ABI must be a build failure.
    bad = base / "mistyped.m"
    bad.write_bytes(runtime.replace(b"extern NSRect oil_mac_v1_frame", b"extern int oil_mac_v1_frame"))
    expect(b"conflicting types" in run(*clang, "-fsyntax-only", bad, status=1).stderr, True)
    print("Verified Apple SDK link, typed ABI, register banks, re-entry, callback exits and faults")
    if os.environ.get("OMAC_TEST_UI") == "1":
        test = base / "probe.m"
        test.write_bytes(runtime + (FIXTURES / "window.m").read_bytes())
        run(*clang, "-DOMAC_PROBE=1", "-DOMAC_CUSTOM_PROBE=1", "-c", test, "-o", base / "probe.o")
        for name in (CONTROL, CRUDE, CRUDE + " with menu"):
            app = base / (name + "-probe")
            run(*clang, base / "probe.o", base / (name + "-gui.o"), *link, "-o", app)
            env = os.environ.copy()
            if name.startswith(CRUDE):
                env["OMAC_CRUDE"] = "1"
            if name.endswith("with menu"):
                env["OMAC_MENU"] = "1"
            expect(run(app, env=env, timeout=20).stdout, b"AppKit controls passed\n")
        print("Exercised controls, keys, resizing, clock, lifecycle, Crude, menu, popover, panel and UTF-8")
    else:
        print("SKIP window events (set OMAC_TEST_UI=1 with access to the logged-in desktop)")


def verify_launcher(driver):
    """A warm checkout can reuse a verified binary but cannot trust just its name."""
    cache = driver.folder / "checkout-cache"
    env = dict(os.environ, OMAC_CACHE_DIR=str(cache))
    env.pop("OMAC_REVISION", None)
    launcher = HERE / "omac"

    def launch():
        expect(run(launcher, "--help", env=env).stdout, driver.run("--help"))

    launch()
    binary, = [f for f in cache.glob("omac-*") if not f.suffix]
    expect(binary.read_bytes(), driver.program.read_bytes())
    stamp = binary.stat().st_mtime_ns
    launch()
    expect(stamp, binary.stat().st_mtime_ns)
    # Replace, don't truncate an existing mapped executable.
    damaged = cache / "damaged"
    damaged.write_bytes(b"invalid")
    damaged.chmod(0o700)
    os.replace(damaged, binary)
    launch()
    expect(binary.read_bytes(), driver.program.read_bytes())
    binary.with_suffix(".json").write_bytes(b"{")
    launch()
    expect(json.loads(binary.with_suffix(".json").read_bytes())["sha256"],
           hashlib.sha256(driver.program.read_bytes()).hexdigest())
    invalid = run(launcher, "--help", status=2, env=dict(env, OMAC_REVISION="missing"))
    expect(b"full source commit" in invalid.stderr, True)


def verify_signing_plan(driver):
    """Exercise the opt-in Developer ID and rejection branches without credentials."""
    import app
    from unittest.mock import patch

    base = driver.folder / "distribution"
    package = base / "Example.app"
    framework = package / "Contents/Frameworks/Sparkle.framework"
    nested = framework / "Versions/B"
    for path in ("Updater.app", "XPCServices/Downloader.xpc", "XPCServices/Installer.xpc"):
        (nested / path).mkdir(parents=True)
    (nested / "Autoupdate").touch()
    identity = "Developer ID Application: Example (TEST)"
    reason = "test-profile"
    options = app.arguments(["bundle", "Example", "--release", "--identity", identity,
                             "--notary-profile", reason])
    with patch.dict(os.environ, OMAC_CACHE_DIR=str(driver.folder / "test-cache")):
        build = app.Build(driver.program, options)
    calls = []

    def record(*args, **kwargs):
        calls.append(args)
        if "notarytool" in args:
            return b'{"status":"Accepted","id":"receipt"}'
        return b""

    with patch.object(app, "run", record):
        app.sign(package, identity)
        order = [a[-1] for a in calls if "--sign" in a]
        expect(order[-2:], [framework, package])
        expect({p.name for p in order[:-2]}, {"Downloader.xpc", "Installer.xpc", "Updater.app", "Autoupdate"})
        for args in calls[:-1]:
            expect(args[0], "/usr/bin/codesign")
            expect("--timestamp" in args and "runtime" in args and "--deep" not in args, True)
        for name, obj in (("app", package), ("dmg", base / "Test.dmg")):
            calls.clear()
            app.notarize(build, obj, base, name)
            expect(build.report[name + "Submission"], "receipt")
            expect(calls[-4][1:3], ("notarytool", "submit"))
            expect(calls[-4][4:7], ("--keychain-profile", reason, "--wait"))
            expect(calls[-3][1:], ("stapler", "staple", obj))
            expect(calls[-2][1:], ("stapler", "validate", obj))
            expect(calls[-1][0], "/usr/sbin/spctl")
    with patch.object(app, "run", return_value=b'{"status":"Invalid","id":"stop"}') as invoked:
        try:
            app.notarize(build, base / "Test.dmg", base, "dmg")
        except app.Error as exc:
            expect("stop" in str(exc), True)
        else:
            raise AssertionError("accepted failed notarization")
        expect(invoked.call_count, 1)


def verify_package(driver):
    root = driver.folder
    cache = root / "sdk-cache"
    env = dict(os.environ, OMAC_CACHE_DIR=str(cache))
    program = driver.program
    project = root / CRUDE

    def report(command, *args, timeout=60):
        data = json.loads(run(program, command, *args, "--json", env=env, timeout=timeout).stdout)
        expect((data["schema"], data["target"], data["ok"], data["command"], data["flags"]),
               ("oil.mac.app.v1", "macos-arm64", True, command, ["--checked"]))
        expect(data["driverSha256"], hashlib.sha256(program.read_bytes()).hexdigest())
        expect(data["tests"]["passed"], 3)
        return data

    first = report("doctor")
    expect((first["machine"], first["translated"], first["cache"]), ("arm64", False, {"host": False, "sdk": False}))
    expect(report("doctor")["cache"], {"host": True, "sdk": True})
    stamp = cache / "sdk.json"
    bad = json.loads(stamp.read_bytes())
    bad["sdk"]["version"] = "0.0"
    stamp.write_text(json.dumps(bad))
    fixed = report("doctor")
    expect(fixed["sdk"], first["sdk"])
    expect(fixed["cache"]["sdk"], False)
    assets = project / "Resources"
    assets.mkdir()
    (assets / "Read me").write_bytes(b"hello")
    release = [project, "--checked", "--release"]
    output = root / "Native Timer.app"
    result = report("bundle", *release, "-o", output)
    expect(result["cache"], dict(host=False, icon=False, sdk=True))
    expect(result["signing"], "adhoc")
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", output)
    contents = output / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    expect(info["CFBundleExecutable"], CRUDE)
    expect(info["CFBundleIdentifier"], "org.example.Crude-window")
    expect((contents / "Resources/Crude-LICENSE.txt").read_bytes(),
           (TEMPLATE / "crude/LICENSE.txt").read_bytes())
    expect((contents / "Resources/Read me").read_bytes(), b"hello")
    icon = (contents / "Resources/AppIcon.icns").read_bytes()
    expect(icon[:4], b"icns")
    expect(int.from_bytes(icon[4:8], "big"), len(icon))
    expect(hashlib.sha256((contents / "MacOS" / CRUDE).read_bytes()).hexdigest(),
           result["executableSha256"])
    warm = report("bundle", *release)
    expect(warm["cache"], dict(host=True, icon=True, sdk=True))
    expect(warm["objectSha256"], result["objectSha256"])
    expect(Path(warm["app"]).is_dir(), True)
    for pin in cache.glob("host-*.json"):
        pin.with_suffix("").write_bytes(b"damaged")
    for pin in cache.glob("icon-*.json"):
        pin.write_bytes(b"{}")
    repaired = report("bundle", *release)
    expect(repaired["cache"], dict(host=False, icon=False, sdk=True))
    expect((Path(repaired["app"]) / "Contents/Resources/AppIcon.icns").read_bytes(), icon)
    expect(report("bundle", *release, "--fresh")["cache"], dict(host=False, icon=False, sdk=False))
    svg = project / "AppIcon.icon/Assets/Dial.svg"
    old = svg.read_bytes()
    svg.write_bytes(old.replace(b"#ffffff", b"#ffc300"))
    changed = report("bundle", *release)
    expect(changed["cache"], dict(host=True, icon=False, sdk=True))
    expect((Path(changed["app"]) / "Contents/Resources/AppIcon.icns").read_bytes() != icon, True)
    svg.write_bytes(old)
    no_app = root / "refused.app"

    def refused(reason, *options, destination=no_app):
        args = [program, "bundle", *release, "-o", destination, *options]
        result = run(*args, env=env, status=2)
        if reason not in result.stderr or b"Traceback" in result.stderr:
            raise AssertionError((args, result.stderr[:750]))
        expect(no_app.exists(), False)
        expect(no_app.with_suffix(".dmg").exists(), False)
        expect(list(root.glob(".omac-*")), [])

    refused(b"already exists", destination=output)
    refused(b"Keychain profile", "--notary-profile", "none")
    refused(b"Developer ID Application", "--identity", "unknown")
    refused(b"Sparkle requires", "--sparkle", "/does/not/exist")
    refused(b"Sparkle.framework path", "--sparkle", "")
    (assets / "link").symlink_to("Read me")
    refused(b"symlink")
    (assets / "link").unlink()
    app_file = project / "mac/window.oil"
    old = app_file.read_bytes()
    app_file.write_bytes(old + b" ")
    refused(b"App.lock mismatch")
    app_file.write_bytes(old)
    model = project / "src/timer.oil"
    old = model.read_bytes()
    model.write_bytes(old.replace(b"== 1498\n", b"== 1000\n"))
    for target, flags in [("Oil", []), ("App", ["--appkit"])]:
        (project / (target + ".lock")).write_bytes(driver.run("lock", project, *flags))
    refused(b"test_pause_resume")
    model.write_bytes(old)
    for target, flags in [("Oil", []), ("App", ["--appkit"])]:
        (project / (target + ".lock")).write_bytes(driver.run("lock", project, *flags))
    if os.environ.get("OMAC_TEST_UI") == "1":
        plist = project / "Info.plist"
        original = plist.read_bytes()
        metadata = plistlib.loads(original)
        metadata.update(SUFeedURL="https://example.invalid/updates.xml", SUPublicEDKey="example")
        plist.write_bytes(plistlib.dumps(metadata))
        refused(b"pass --sparkle")
        data = report("profile", project, "--seconds", "2", "--press", "2")
        expect(data["updates"], False)
        expect("SUFeedURL" in plistlib.loads((Path(data["app"]) / "Contents/Info.plist").read_bytes()), False)
        expect(plistlib.loads(plist.read_bytes()), metadata)
        plist.write_bytes(original)
        probe = data["profile"]
        expect(probe["button"], 2)
        expect(probe["launchToDisplayMs"] > 0, True)
        expect((probe["launchFrames"], probe["launchBitmaps"]), (1, 1))
        expect((probe["initial"]["timerEvents"], probe["initial"]["framesCopied"]), (0, 0))
        expect(probe["second"]["timerEvents"] > 0, True)
        expect(probe["second"]["framesCopied"] > 0, True)
        for phase in ("initial", "second"):
            sample = probe[phase]
            expect(sample["wallMs"] >= 900 and sample["cpuMs"] >= 0 and sample["cpuPercent"] >= 0, True)
            expect(sample["peakResidentBytes"] >= sample["residentBytes"] > 0, True)
            expect(sample["physicalFootprintBytes"] > 0, True)
            expect(sample["bitmapAllocations"], 0)
        # The dev launcher must execute the signed binary and forward its exit.
        old_ui = app_file.read_bytes()
        app_file.write_bytes(old_ui.replace(b'    mac_window("Focus", 420, 272)', b"    process_exit(29)"))
        (project / "App.lock").write_bytes(driver.run("lock", project, "--appkit"))
        proc = run(program, "dev", project, "--checked", "--json", status=29, env=env)
        expect(json.loads(proc.stdout)["command"], "dev")
        app_file.write_bytes(old_ui)
        (project / "App.lock").write_bytes(driver.run("lock", project, "--appkit"))
    if first["optionalTools"]["actool"]:
        result = report("bundle", *release, "--composer")
        expect((Path(result["app"]) / "Contents/Resources/Assets.car").is_file(), True)
    else:
        print("SKIP Icon Composer (requires Xcode actool)")
    if os.environ.get("OMAC_TEST_PACKAGE") == "1":
        data = report("bundle", *release, "--dmg", timeout=180)
        dmg = Path(data["diskImage"])
        expect(hashlib.sha256(dmg.read_bytes()).hexdigest(), data["diskImageSha256"])
        mount = root / "mount"
        mount.mkdir()
        run("/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", mount, dmg)
        try:
            expect(os.readlink(mount / "Applications"), "/Applications")
            run("/usr/bin/codesign", "--verify", "--strict", "--deep", mount / Path(data["app"]).name)
        finally:
            run("/usr/bin/hdiutil", "detach", mount)
        print("Mounted the verified disk image read-only and checked its inner app and Applications link")
    print("Verified SDK doctor, app contents, cache repair, stale and failed inputs and ad hoc signing")
