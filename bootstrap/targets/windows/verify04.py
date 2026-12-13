"""Exercise the portable 0.4 syntax and locked projects on each PE compiler host."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
TESTS = BOOT / "tests"
STOCK = BOOT / "examples/project"
STOCK_TESTS = (
    b'{"schema":"oil.driver.tests.v1","tests":[{"name":"test_exact_stock","ok":true},'
    b'{"name":"test_shortfall","ok":true},{"name":"test_remaining","ok":true}],'
    b'"passed":3,"failed":0,"ok":true}\n'
)
READINGS = b"sample 0 = 42 V\nsample 1 = missing\nsample 2 = 0 V\nreference = 12 V\n"
PORTABLE = b"samples\n0=194\n1=181\n2=1\n3=42\n4=0\n5=0\n6=1\n7=0\n8=1\n9=255\n"
BUNDLE = ("readings", "visits", "iteration", "messages", "tickets", "layout", "slices")
REFERENCE = b"\0B\r\nC\xff"
COMPARISONS = (("same", REFERENCE, 0), ("changed", b"\0B\n\rC\xff", 1),
               ("short", REFERENCE[:-1], 1), ("long", REFERENCE + b"\0", 1))


def programs(folder, loops, text, enums):
    # The proof fixture uses a callback on Linux. Keep its nested loops,
    # exact byte ranges and both exits, calling the same helper directly.
    for suite in (loops, text):
        for path, output in suite["programs"](folder):
            if path.stem == "routes":  # higher-order functions
                continue
            if path.stem == "proof":
                source = path.read_text().replace("apply(next,40)", "next(40)")
                source = "\n".join(line for line in source.splitlines() if not line.startswith("fn apply("))
                path.write_text(source)
            yield path.stem, [path], output
    yield "iteration", [HERE.parent / "wasm/iteration.oil"], PORTABLE
    yield "readings", [HERE / "readings.oil"], READINGS

    def fixture(name, source, output):
        path = folder / (name + ".oil")
        path.write_text(source)
        return name, [path], output

    # Same identifier for the contextual builtin and an ordinary helper.
    yield fixture("context", '''
fn format(n:u64)->u64{wrap_add(n,1)}
fn main()->unit needs{native,stdout}{
    let f=41;
    print(f"{ // } f"ignored {also_ignored()}"
        match some(f) {some(n){format(n)} none{0}} }",);
    match format(0,8,f"{{{format(f)}}}",) {ok(s){print(s)}err(e){print(e)}};
    print(bytes_remaining())
}''', b"42\n{42}\n8388603\n")
    # The full capture test also uses Linux stdin save/restore and stderr.
    # Preserve the 4 MiB boundary, partial overflow, NUL and packed writes.
    capture = (TESTS / "capture/main.oil").read_text()
    capture = capture.replace("native, stdout, stderr, stdin, fs", "native, stdout")
    capture = "\n".join(line for line in capture.splitlines()
                        if not any(f in line for f in ("stdin_save(", "stdin_restore(", "write_error(")))
    yield fixture("capture", capture,
                  'before\n{"scene":18446744073709551615\nλ}\n0'.encode() + b"\x00ABA\x01OK\nafter\n")
    yield fixture("relative", '''
fn label(s:u64)->result<bytes,u64> needs{native,stdout}{format(s,3,f"abc")}
fn main()->unit needs{native,stdout}{
    borrow tail=packed_slice(104,1);
    match label(10) {ok(s){print(s)}err(e){print(e)}};
    print(slice_len(tail))
}''', b"abc\n1\n")

    base = TESTS / "native-enums/pass"
    for path in sorted(base.glob("*.oil")):
        if path.stem != "graph":  # callback parameters
            yield path.stem, [path], path.with_suffix(".out").read_bytes()
    modules = folder / "imports"
    shutil.copytree(base / "imports", modules)
    expected = (modules / "main.out").read_bytes()
    yield "imported", [modules / "main.oil"], expected
    explicit = []
    for name in ("main", "readings", "types"):
        path = folder / ("explicit-" + name + ".oil")
        lines = (modules / (name + ".oil")).read_text().splitlines()
        path.write_text("\n".join(line for line in lines if not line.startswith("use ")))
        explicit.append(path)
    yield "explicit", explicit, expected
    yield "oenum", [BOOT / "tools/oenum/example.oil"], b"42\noffline\nno data\nready\n"
    yield fixture("full-table", enums["full_table"](), b"42\n")
    for first, end in ((0, 255), (255, 256)):
        for generic, kind in ((True, "generic"), (False, "concrete")):
            yield fixture(f"{kind}-{first}", *enums["matrix"](generic, first, end))


def rejections(loops, text, enums):
    for source, reason, code in loops["invalid"]():
        if code == "discarded-result" or "fn(" in source:
            continue
        yield source, "missing native effect" if reason == "missing effect" else reason
    for source, reason, code in text["failures"]():
        if code == "discarded-result":
            continue
        # PE checks workspace effects at the closing parenthesis. The
        # entry point is outside the helper namespace on this target.
        if "@cell(0)" in source:
            assert reason == "missing effect"
            source, reason = source.replace("@cell(0)", "cell(0)@"), "workspace requires native"
        if "@main()" in source:
            assert reason == "recursive call cycle"
            reason = "unknown function"
        yield source, reason
    for name, source, message in enums["negatives"]():
        if name == "discard":  # no --must-use
            continue
        if "fn main()" not in source:
            source += "\nfn main()->unit{}"
        yield source, message
    # A first arm with the wrong result type must not erase an explicit
    # context and cause a misleading diagnostic at a later constructor.
    cases = runpy.run_path(str(TESTS / "result-option-cross/cases.py"))
    direct = {label: cases["unwrap"](p) for label, p, _ in cases["programs"]()}
    for label, source, reason in cases["rejections"]("pe", direct):
        if label == "match-join":
            yield source, reason
    for effect in ("native", "stdout"):
        for expression in ("capture_begin(0,1)", "capture_end()"):
            yield f"fn main()->unit needs{{{effect}}}{{let r=@{expression};}}", "missing effect"
    yield 'fn main()->unit needs{native,stdout}{let r=capture_begin(1,true@);}', "invalid arguments"


def verify(work, runners, run, rebuilt, check_pe):
    folder = work / "portable"
    folder.mkdir()
    # These shared generators also produce independent, lowered controls.
    loops = runpy.run_path(str(TESTS / "native-iteration/verify.py"))
    text = runpy.run_path(str(TESTS / "native-interpolation/verify.py"))
    enums = runpy.run_path(str(TESTS / "native-enums/cases.py"))
    hosts = dict(runners)
    if rebuilt:
        hosts["pe"] = rebuilt
    # Verify the independent binary comparison fallback before bundling it.
    shutil.copyfile(HERE / "binary-equal.oil", folder / "binary-equal.oil")
    comparator = folder / "binary-equal.exe"
    for host, command in hosts.items():
        exe = f"portable/binary-equal-{host}.exe"
        run([*command, "check", "portable/binary-equal.oil"])
        run([*command, "build", "portable/binary-equal.oil", "-o", exe])
        if not comparator.exists():
            shutil.copyfile(work / exe, comparator)
        assert (work / exe).read_bytes() == comparator.read_bytes()
    check_pe(comparator.read_bytes(), True, uses_stdin=True, cells=True, file_read=True)
    if rebuilt:
        (folder / "reference.bin").write_bytes(REFERENCE)
        for _, data, status in COMPARISONS:
            p = run([rebuilt[0], comparator, "portable/reference.bin"], status, data)
            assert not p.stdout and not p.stderr
    images = {}
    for name, paths, output in programs(folder, loops, text, enums):
        assert name not in images
        local = []
        for path in paths:
            if folder not in path.parents:
                path = Path(shutil.copyfile(path, folder / path.name))
            local.append(str(path.relative_to(work)))
        for host, command in hosts.items():
            report = run([*command, "check", "--json", *local])
            assert not report.stderr and json.loads(report.stdout)["ok"], report
            exe = f"portable/{name}-{host}.exe"
            built = run([*command, "build", *local, "-o", exe])
            assert not built.stdout and not built.stderr, built
            image = (work / exe).read_bytes()
            assert images.setdefault(name, image) == image, (name, host)
            assert image.startswith(b"MZ") and len(image) == json.loads(report.stdout)["imageBytes"]
        if name.startswith("concrete-"):
            assert image == images[name.replace("concrete-", "generic-")]
        if name in ("tickets", "tickets-lowered", "capture"):
            check_pe(image, False, helpers=4 if name == "capture" else 3, cells=True,
                     output_page=name == "capture", snapshots=name != "capture", capture=True)
        if name in BUNDLE:
            (folder / f"{name}.exe").write_bytes(image)
            (folder / f"{name}.out").write_bytes(output)
        if rebuilt:
            result = run([rebuilt[0], work / exe])
            assert result.stdout == output and not result.stderr, (name, result)
    failures = list(rejections(loops, text, enums))
    for index, (marked, message) in enumerate(failures):
        path = f"portable/reject-{index}.oil"
        before, after = ("// π\r\n" + marked).encode().split(b"@")
        (work / path).write_bytes(before + after)
        line, column = before.count(b"\n") + 1, len(before) - before.rfind(b"\n")
        for command in hosts.values():
            p = run([*command, "check", "--json", path], 2)
            issue, = json.loads(p.stdout)["diagnostics"]
            assert not p.stderr and issue == dict(code="check", message=message, file=path, line=line,
                                                   column=column, byte=len(before), combinedByte=len(before)), (p, message)
            dest = f"portable/rejected-{index}.exe"
            p = run([*command, "build", path, "-o", dest], 2)
            assert not p.stdout and not (work / dest).exists()
            assert p.stderr == f"{path}:{line}:{column}: {message} at byte {len(before)}\n".encode(), p
    print(f"Checked {len(images)} portable PE programs, 256 enum layouts and {len(failures)} "
          f"rejections with {', '.join(hosts)}")
    projects(work, hosts, run, rebuilt)


def pin(root, sources):
    return b"".join(hashlib.sha256((root / name).read_bytes()).hexdigest().encode() + b"  "
                    + name.encode() + b"\n" for name in ["Oil.pack", *sources])


def projects(work, hosts, run, rebuilt):
    portable = work / "portable"
    images = {}

    def valid(name, root, sources, expected, tests=None, args=()):
        relative = str(root.relative_to(work))
        lock = pin(root, sources)
        assert (root / "Oil.lock").read_bytes() == lock
        for host, command in hosts.items():
            project = [*command, "project"]
            candidate = f"portable/{name}-{host}.lock"
            p = run([*project, "lock", relative])
            assert p.stdout == lock and not p.stderr
            p = run([*project, "lock", relative, "-o", candidate])
            assert not p.stdout and not p.stderr and (work / candidate).read_bytes() == lock
            run([*project, "lock", relative, "-o", candidate], 2)
            assert (work / candidate).read_bytes() == lock
            p = run([*project, "check", relative])
            report = json.loads(p.stdout)
            assert report["ok"] and report["schema"] == "oil.check.v1" and not p.stderr
            assert report["sourceBytes"] == sum((root / f).stat().st_size + 1 for f in sources) - 1
            for action in ("build", "test") if tests else ("build",):
                exe = f"portable/{name}-{host}-{action}.exe"
                p = run([*project, action, relative, "-o", exe])
                assert not p.stdout and not p.stderr
                image = (work / exe).read_bytes()
                assert images.setdefault((name, action), image) == image
                if action == "build":
                    assert report["imageBytes"] == len(image)
                    other = f"portable/{name}-{host}-plain.exe"
                    run([*command, "build", *(relative + "/" + s for s in sources), "-o", other])
                    assert (work / other).read_bytes() == image
                if host == "pe":
                    status, output = tests if action == "test" else (0, expected)
                    p = run([rebuilt[0], work / exe, *(args if action == "build" else ())], status)
                    assert p.stdout == output and not p.stderr, p
        assert (root / "Oil.lock").read_bytes() == lock

    stock = portable / "counter"
    shutil.copytree(STOCK, stock)
    valid("counter", stock, ["vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"],
          b"Remaining stock: 12\n", (0, STOCK_TESTS))
    greeting = portable / "hello μ"
    shutil.copytree(BOOT / "tools/opack/example", greeting)
    valid("hello", greeting, ["vendor/base/name.oil", "vendor/greet/prefix.oil", "vendor/greet/greeting.oil",
                              "vendor/label/label.oil", "src/main.oil"], b"Hello, Ada\n", args=["Ada"])
    # The two files use the same private name. One public test fails, a
    # private test is ignored, and the last public test must still execute.
    demo = portable / "demo"
    demo.mkdir()
    paths = ["lib.oil", "main.oil"]
    body = (b'private fn local()->u64{41}\nfn test_left()->bool{local()==41}\n'
            b'private fn test_hidden()->bool{false}\n')
    (demo / "lib.oil").write_bytes(body)
    (demo / "main.oil").write_text('''use lib;
private fn local()->u64{42}
fn test_miss()->bool{false}
fn test_right()->bool{local()==42}
fn main()->unit needs{stdout}{print(f"value {local()}")}
''')
    # SHA-256 padding transitions, including the empty message.
    for size in (0, 55, 56, 63, 64, 65, 119, 120, 127, 128, 129):
        name = f"blank{size}.oil"
        (demo / name).write_bytes("// μ".encode().ljust(size)[:size])
        paths.append(name)
    prefix = b"root demo\r\npackage demo # ok\r\n"
    (demo / "Oil.pack").write_bytes(prefix + b"".join(b"\tsource " + path.encode() + b"\r\n"
                                                        for path in [paths[1], paths[0], *paths[2:]]))
    lock = demo / "Oil.lock"
    lock.write_bytes(pin(demo, paths))
    valid("demo", demo, paths, b"value 42\n", (1, (
        b'{"schema":"oil.driver.tests.v1","tests":[{"name":"test_left","ok":true},'
        b'{"name":"test_miss","ok":false},{"name":"test_right","ok":true}],'
        b'"passed":2,"failed":1,"ok":false}\n')))

    def invalid(reason, target="Oil.pack", *, action="lock", reject_image=False):
        for command in hosts.values():
            project = [*command, "project"]
            other = ["-o", "absent.exe"] if action == "test" else []
            p = run([*project, action, "portable/demo", *other], 2)
            if action == "check":
                issue, = json.loads(p.stdout)["diagnostics"]
                assert not p.stderr and issue["file"] == target and reason in issue["message"], p
            else:
                assert not p.stdout and reason.encode() in p.stderr, p
            if reject_image:
                for mode in ("build", "test"):
                    run([*project, mode, "portable/demo", "-o", "absent.exe"], 2)
            assert not (work / "absent.exe").exists()

    good = lock.read_bytes()
    (demo / "lib.oil").write_bytes(body + b"// stale")
    invalid("package demo, lib.oil", "Oil.lock", action="check", reject_image=True)
    (demo / "lib.oil").write_bytes(body)
    for malformed in (b"", good[:-1], good[1:], good.replace(b"  ", b" ", 1),
                      good.replace(b"\n", b"\r\n"), good.upper(), good + good[-75:]):
        lock.write_bytes(malformed)
        invalid("Oil.lock", "Oil.lock", action="check")
        assert lock.read_bytes() == malformed
    lock.write_bytes(good)
    pack = demo / "Oil.pack"
    pack.write_bytes(pack.read_bytes() + b"# stale\n")
    invalid("mismatch for Oil.pack", "Oil.lock", action="check", reject_image=True)
    pack.write_bytes(prefix + b"source main.oil\n")
    invalid("unlisted import: lib.oil")
    for path in ("../other.oil", "/abs.oil", "C:/drive.oil", "src//file.oil", ".hidden.oil",
                 "src/./main.oil", "folder./main.oil", "a\\b.oil", "foo:bar.oil", "wrong.txt"):
        pack.write_bytes(prefix + b"source " + path.encode())
        invalid("invalid source path")
    for path in ("aUx.oil", "CON.device.oil", "PrN/x.oil", "a/NUL.oil", "lpt1.oil", "Com9/x.oil"):
        pack.write_bytes(prefix + b"source " + path.encode())
        invalid("reserved device name")
    for broken, reason in [
        (b"source a.oil\nsource A.oil", "duplicate source path"),
        (b"source x.oil extra", "expected one argument"),
        (b"unknown x", "unknown directive"), (b"package demo", "duplicate package"),
        (b"dep x\ndep x", "duplicate dependency"), (b"dep x", "unknown package"),
        (b"dep x\npackage x\ndep demo", "dependency cycle"), (b"", "package has no sources"),
        (b"source lib.oil\npackage x\nsource x.oil", "unreachable package"),
        (b"source lib.oil\r", "expected LF after CR"), (b"#\0", "invalid byte"),
    ]:
        pack.write_bytes(prefix + broken)
        invalid(reason)
    (demo / "main.oil").write_text("fn main()->unit{}")
    pack.write_bytes(prefix + b"source main.oil\n")
    lock.write_bytes(pin(demo, ["main.oil"]))
    invalid("no project tests", action="test")
    for signature in ("(n:u64)->bool{true}", "()->u64{1}", "()->bool needs{stdout}{true}"):
        (demo / "main.oil").write_text(f"fn test_bad{signature}\nfn main()->unit{{}}")
        lock.write_bytes(pin(demo, ["main.oil"]))
        invalid("expected pure fn test_", action="test")
    (demo / "main.oil").write_text("fn main()->unit{let x=missing;}")
    lock.write_bytes(pin(demo, ["main.oil"]))
    invalid("unknown binding", "main.oil", action="check", reject_image=True)
    print("Checked SHA-256 locks, imports, private helpers, failing tests, stale pins and invalid paths")


def compare(reference, actual):
    # Some Wine builds reject /b with status 2. A genuine mismatch
    # (status 1) must still fail. Never compare binary files in text mode.
    return [fr"fc.exe /b {reference} {actual} >nul",
            fr"if errorlevel 2 .\binary-equal.exe {reference} <{actual}",
            "if errorlevel 1 goto failed"]


def bundle_comparator(folder):
    for ext in (".oil", ".exe"):
        name = "binary-equal" + ext
        shutil.copyfile(folder.parent / "rebuild/portable" / name, folder / name)
    commands = ["set test=binary comparison"]
    (folder / "reference.bin").write_bytes(REFERENCE)
    for name, data, status in COMPARISONS:
        (folder / f"compare-{name}.bin").write_bytes(data)
        commands.extend([
            fr".\binary-equal.exe reference.bin <compare-{name}.bin",
            f'if not "%errorlevel%"=="{status}" goto failed',
        ])
    return commands


def bundle(folder, cases, programs, commands):
    """Include both the programs and the project workflow in verify.cmd."""
    portable = folder.parent / "rebuild/portable"
    for name in BUNDLE:
        label = f"portable-{name}"
        source = (portable / (name + ".oil")).read_bytes()
        expected = (portable / (name + ".out")).read_bytes()
        programs[label] = source, expected
        cases.append((label, (portable / (name + ".exe")).read_bytes(), b"", expected, 0))
    shutil.copytree(STOCK, folder / "counter")
    (folder / "counter-tests.bin").write_bytes(STOCK_TESTS)
    (folder / "counter.bin").write_bytes(b"Remaining stock: 12\n")
    commands.extend([
        "set test=locked counter",
        r".\actual\stage3.exe project lock counter -o actual\Oil.lock",
        'if not "%errorlevel%"=="0" goto failed',
        *compare(r"counter\Oil.lock", r"actual\Oil.lock"),
        r".\actual\stage3.exe project check counter >actual\check.bin",
        'if not "%errorlevel%"=="0" goto failed',
    ])
    for action, name in (("build", "counter"), ("test", "counter-tests")):
        commands.extend([
            fr".\actual\stage3.exe project {action} counter -o actual\{name}.exe",
            'if not "%errorlevel%"=="0" goto failed',
            fr".\actual\{name}.exe >actual\output.bin",
            'if not "%errorlevel%"=="0" goto failed',
            *compare(f"{name}.bin", r"actual\output.bin"),
            fr"del actual\{name}.exe",
        ])
    commands.append(r"del actual\Oil.lock actual\check.bin")
