"""Exercise the standalone Mac project driver, including Linux cross builds."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
MAC = BOOT / "targets/macos"
DARWIN = platform.system() == "Darwin"
STRICT = ["--must-use", "--strict-borrows"]
sys.path.insert(0, str(MAC))
from verify import expect, verify_image


def command(*args, **kwargs):
    return subprocess.run(args, capture_output=True, timeout=90, **kwargs)


def checked(*args, **kwargs):
    proc = command(*args, **kwargs)
    if proc.returncode != 0 or proc.stderr:
        raise AssertionError((args, proc.returncode, proc.stdout[:1024], proc.stderr[:1024]))
    return proc.stdout


def signed(path):
    verify_image(path.read_bytes())
    if DARWIN:
        checked("/usr/bin/codesign", "--verify", "--strict", path)


def digest(root, paths):
    return b"".join(hashlib.sha256((root / path).read_bytes()).hexdigest().encode()
                    + b"  " + path.encode() + b"\n" for path in ["Oil.pack", *paths])


class Driver:
    def __init__(self, folder, program, compiler, runner, *, cross=False):
        self.folder, self.program, self.compiler = folder, program, compiler
        self.runner, self.cross = runner, cross
        folder.mkdir()
        self.empty = folder / "empty"
        self.temp = folder / "launch"
        self.empty.mkdir()
        self.temp.mkdir()
        self.env = {"PATH": str(self.empty), "TMPDIR": str(self.temp), "OMAC_VALUE": "a=b"}
        if runner and "LD_LIBRARY_PATH" in os.environ:
            self.env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
        if runner is not None:
            from adapter import router
            self.router = router(folder, runner)

    def run(self, *args, status=0, error=None, stderr=b"", data=b"", mode="normal"):
        if self.cross or DARWIN:
            proc = command(self.program, *args, cwd=self.empty, env=self.env, input=data)
        else:
            from adapter import execute
            proc = execute(self.folder, self.runner, self.program.read_bytes(), args, data, mode,
                           env=self.env, router=self.router, timeout=90)
        if proc.returncode != status or (error is None and proc.stderr != stderr) or (
                error is not None and (error not in proc.stderr or proc.stdout)):
            raise AssertionError((args, status, error, proc.returncode, proc.stdout[:1024], proc.stderr[:1024]))
        expect(list(self.temp.iterdir()), [])
        expect(list(self.empty.iterdir()), [])
        return proc.stdout

    def target(self, path, status=0, args=(), data=b""):
        signed(path)
        if DARWIN:
            proc = command(path, *args, env=self.env, cwd=self.empty, input=data)
        elif self.runner is not None:
            from adapter import execute
            proc = execute(self.folder, self.runner, path.read_bytes(), args, data, env=self.env)
        else:
            return None
        expect((proc.returncode, proc.stderr), (status, b""))
        return proc.stdout

    def relock(self, root, paths):
        lock = digest(root, paths)
        expect(self.run("lock", root), lock)
        (root / "Oil.lock").write_bytes(lock)

    def suite(self, root, passed, failed=0):
        output = self.folder / f"tests-{root.name}-{passed}-{failed}"
        expect(self.run("test", root, "--checked", "-o", output), b"")
        status = int(failed != 0)
        raw = self.target(output, status)
        if raw is None:
            return
        if not self.cross:
            expect(self.run("test", root, "--checked", status=status), raw)
        report = json.loads(raw)
        expect((report["schema"], report["passed"], report["failed"], report["ok"]),
               ("oil.driver.tests.v1", passed, failed, failed == 0))
        expect(len(report["tests"]), passed + failed)
        if failed:
            names = {case["name"]: case["ok"] for case in report["tests"]}
            expect((names["test_failure"], names["test_later"], "test_private" in names),
                   (False, True, False))

    def compare(self, name, expected, count):
        root = Path(shutil.copytree(BOOT / "examples" / name, self.folder / name))
        lock = (root / "Oil.lock").read_bytes()
        paths = [line[66:] for line in lock.decode().splitlines()[1:]]
        expect(digest(root, paths), lock)
        expect(self.run("lock", root), lock)
        direct, output = self.folder / f"direct-{name}", self.folder / f"app-{name}"
        for flags in [[], ["--checked"]]:
            report = checked(self.compiler, "check", "--json", "--all", *(flags or STRICT), *paths, cwd=root)
            expect(self.run("check", root, *flags), report)
        checked(self.compiler, "build", *STRICT, *paths, "-o", direct, cwd=root)
        expect(self.run("build", root, "-o", output), b"")
        self.run("build", root, "-o", output, status=2)
        expect(output.read_bytes(), direct.read_bytes())
        out = self.target(output)
        if out is not None:
            expect(out, expected)
        if not self.cross:
            expect(self.run("run", root), expected)
        self.suite(root, count)
        expect((root / "Oil.lock").read_bytes(), lock)
        expect(digest(root, paths), lock)
        return root

    def pins(self, root):
        vendor = root / "vendor/stock/order.oil"
        original = vendor.read_bytes()
        vendor.write_bytes(original + b"\n")
        unpublished = self.folder / "unpublished"
        for verb in ["check", "build", "test"] + ([] if self.cross else ["run"]):
            flags = ["-o", unpublished] if verb in ("build", "test") else []
            self.run(verb, root, *flags, status=2,
                     error=b"package stock: Oil.lock mismatch: vendor/stock/order.oil")
            expect(unpublished.exists(), False)
        hidden = vendor.with_name("extra.oil")
        hidden.write_bytes(b"fn extra()->unit{}")
        vendor.write_bytes(b"use extra;\n" + original)
        for verb in ["lock", "check"]:
            self.run(verb, root, status=2, error=b"unlisted import: vendor/stock/extra.oil")
        vendor.unlink()
        vendor.symlink_to(hidden)
        self.run("lock", root, status=2, error=b"symlink")
        vendor.unlink()
        vendor.write_bytes(original)
        lock = root / "Oil.lock"
        saved = lock.read_bytes()
        lock.unlink()
        self.run("check", root, status=2, error=b"missing file: Oil.lock")
        lock.write_bytes(saved + b"extra\n")
        self.run("check", root, status=2, error=b"unexpected data")
        lock.write_bytes(saved)
        with (root / "Oil.pack").open("ab") as stream:
            stream.write(b"# changed pin\n")
        self.run("check", root, status=2, error=b"package counter: Oil.lock mismatch: Oil.pack")
        self.run("lock", root)
        expect(lock.read_bytes(), saved)

    def private(self, root):
        paths = ["src/left.oil", "src/right.oil", "src/main.oil"]
        for path in paths[:2]:
            with (root / path).open("ab") as stream:
                stream.write(b"\nprivate fn test_private()->bool{ false }\n")
        main = root / paths[-1]
        with main.open("ab") as stream:
            stream.write(b'\n// fn test_comment()->bool{false}\n'
                         b'fn text()->bytes{"fn test_string()->bool{false}"}\n'
                         b'fn test_failure()->bool{false}\nfn test_later()->bool{true}\n')
        self.relock(root, paths)
        self.suite(root, 5, 1)
        with main.open("ab") as stream:
            stream.write(b"fn invalid()->u64{edge(3)}\n")
        self.relock(root, paths)
        output = self.folder / "unpublished"
        for verb in ["check", "build", "test"]:
            flags = [] if verb == "check" else ["-o", output]
            issue = json.loads(self.run(verb, root, *flags, status=2))["diagnostics"][0]
            expect((issue["code"], issue["message"], issue["file"]),
                   ("name", "unknown function", paths[-1]))
            expect(output.exists(), False)

    def diagnostics(self):
        root = self.folder / "library with spaces"
        root.mkdir()
        (root / "Oil.pack").write_bytes(b"root lib\npackage lib\nsource unit.oil\n")
        source = root / "unit.oil"
        source.write_bytes(b"fn test_only()->bool{true}")
        self.relock(root, [source.name])
        self.suite(root, 1)
        output = self.folder / "unpublished"
        for code, error in [
            (b"private fn test_hidden()->bool{true}", b"no project tests"),
            (b"fn test_arg(x:u64)->bool{x==0}", b"expected pure"),
            (b"fn test_result()->u64{1}", b"expected pure"),
            (b"fn test_io()->bool needs{stdout}{print(1);true}", b"expected pure"),
            (b"fn test_" + b"x" * 15000 + b"()->bool{true}", b"test driver too large"),
            (b"fn f()->u64 needs{native,fs}{omac_pid()}", b"unknown function"),
            (b"fn f()->unit needs{native}{let x=slice_put(packed_slice(0,1),0,1);}", b"discarded-result"),
            (b"fn f()->unit needs{native}{borrow b=packed_slice(0,1);let x=packed_set(0,1);"
             b"let n=slice_len(b);}", b"write overlaps borrowed slice"),
        ]:
            source.write_bytes(code)
            self.relock(root, [source.name])
            report = self.run("test", root, "-o", output, status=2)
            if error not in report:
                raise AssertionError((error, report))
            expect(output.exists(), False)
        source.write_bytes(b"fn test_one()->bool{true}\nfn main()->unit needs{native,stdout}{"
                           b"let n=put_cell(99,80);borrow b=packed_slice(14,1);"
                           b"let v=packed_set(cell(99),35);print(slice_len(b))}")
        self.relock(root, [source.name])
        self.run("check", root)
        for verb in ["check", "build", "test"] + ([] if self.cross else ["run"]):
            flags = ["-o", output] if verb in ("test", "build") else []
            report = self.run(verb, root, "--checked", *flags, status=2)
            expect(b"cannot prove write disjoint" in report, True)
            expect(output.exists(), False)

    def large(self):
        # One complete 3 MiB file uses all of opack's high scratch, including
        # the future path table. The second fits the 4 MiB boundary exactly.
        root = self.folder / "large"
        root.mkdir()
        (root / "Oil.pack").write_bytes(b"root app\npackage app\nsource a.oil\nsource b.oil\n")
        for name, size, body in [
            ("a.oil", 3 * 1024**2, b"\nfn answer()->u64{42}"),
            ("b.oil", 1024**2 - 1, b"\nfn main()->unit needs{stdout}{print(answer())}"),
        ]:
            (root / name).write_bytes(b"//".ljust(size - len(body), b"x") + body)
        (root / "Oil.lock").write_bytes(digest(root, ["a.oil", "b.oil"]))
        output = self.folder / "large-app"
        self.run("build", root, "-o", output)
        out = self.target(output)
        if out is not None:
            expect(out, b"42\n")
        if self.cross or DARWIN:
            with (root / "b.oil").open("ab") as stream:
                stream.write(b" ")
            self.run("lock", root, status=2, error=b"combined source exceeds 4 MiB")

    def peek(self):
        # A generic enum distinguishes NUL from EOF. Each file read runs
        # on_exit before returning, including when try forwards ENOENT.
        root = self.folder / "Peek starter"
        paths = ["src/input.oil", "src/main.oil"]
        self.run("new", root, "--template", "peek")
        for path in ["Oil.pack", "Oil.lock", *paths]:
            expect((root / path).read_bytes(), (HERE / "peek" / path).read_bytes())
        expect(self.run("lock", root), digest(root, paths))
        report = checked(self.compiler, "check", "--json", "--all", "--checked", *paths, cwd=root)
        expect(self.run("check", root, "--checked"), report)
        self.suite(root, 2)
        direct, app = self.folder / "direct-peek", self.folder / "peek"
        checked(self.compiler, "build", "--checked", *paths, "-o", direct, cwd=root)
        self.run("build", root, "--checked", "-o", app)
        expect(app.read_bytes(), direct.read_bytes())
        nul, empty, missing = (self.folder / name for name in ["nul", "zero bytes", "missing"])
        nul.write_bytes(b"\0a")
        empty.write_bytes(b"")
        args = [nul, "-", missing, empty, "-"]
        expected = f"{nul} byte 0\n- byte 66\n{missing} error 2\n{empty} empty\n- byte 67\n".encode()
        out = self.target(app, status=1, args=args, data=b"BC")
        if out is not None:
            expect(out, expected)
        if not self.cross:
            expect(self.run("run", root, "--checked", "--", *args, status=1, data=b"BC"), expected)

    def starter(self):
        root = self.folder / "new cli"
        create = ["new", root, "--template", "cli"]
        self.run("new", root, "--template", "invalid", status=2, error=b"usage")
        expect(root.exists(), False)
        self.run(*create)
        self.run(*create, status=2, error=b"fresh directory")
        paths = ["src/main.oil"]
        expect((root / "Oil.lock").read_bytes(), digest(root, paths))
        self.suite(root, 2)
        if self.cross:
            for args in [["test", root], ["run", root]]:
                self.run(*args, status=2, error=b"requires Apple silicon")
            return
        expect(self.run("run", root), b"Hello, world!\n")
        expect(self.run("run", root, "--checked", "--", "Oil dev"), b"Hello, Oil dev!\n")
        if not DARWIN:
            for trap in (15, 244):
                self.run("run", root, mode=trap, status=2, error=b"cannot launch executable, errno 13")
        (root / paths[0]).write_bytes(
            b'fn main()->unit needs{native,args,env,stdin,stdout,stderr}{print(argc());'
            b'print(arg(0));print(arg(1));print(arg(2));print(env("OMAC_VALUE"));'
            b'print(read_byte());let _discard_note=write_error("note");process_exit(37)}')
        self.relock(root, paths)
        expect(self.run("run", root, "--", "", "a b", "--checked", status=37, data=b"Z",
                        stderr=b"note"), b"3\n\na b\n--checked\na=b\n90\n")

    def verify(self):
        self.run("--help")
        for bad in [[], ["build", "."], ["check", ".", "--checked", "--checked"],
                    ["test", ".", "-o", ""], ["lock", ".", "--checked"], ["run", ".", "arg"]]:
            self.run(*bad, status=2, error=b"usage")
        self.pins(self.compare("project", b"Remaining stock: 12\n", 3))
        self.private(self.compare("tiles", b"3\n", 4))
        self.peek()
        self.diagnostics()
        self.large()
        self.starter()
        from app_tests import verify_objects
        verify_objects(self)
        print("Checked all four mac-app variants, separate locks, Mach-O relocations and typed AppKit imports")


def selfhost(tmp, runner, mac):
    """Use only Darwin executables to regenerate the exact installed image."""
    from adapter import execute
    from assemble import assemble

    def run(program, *args):
        proc = execute(tmp, runner, program.read_bytes(), args, timeout=90)
        expect((proc.returncode, proc.stdout, proc.stderr), (0, b"", b""))

    seed = BOOT / "seeds/oil-macos-arm64"
    run(seed, "build", *STRICT, MAC / "prepare.oil", "-o", tmp / "prepare")
    run(tmp / "prepare", BOOT / "oil.oil", tmp / "before.oil", tmp / "after.oil")
    assemble(tmp)
    builder = tmp / "builder"
    run(seed, "build", *STRICT, tmp / "before.oil", MAC / "literals.oil", tmp / "after.oil",
        MAC / "sha256.oil", MAC / "image.oil", MAC / "stat.oil", MAC / "redirect.oil",
        tmp / "builder-runtime.oil", MAC / "macho.oil", HERE / "launcher.oil", "-o", builder)
    run(builder, "build", *STRICT, tmp / "pack.oil", MAC / "sha256.oil", tmp / "compiler.oil",
        tmp / "snapshot.oil", HERE / "main.oil", tmp / "entry.oil", "-o", tmp / "rebuilt")
    expect((tmp / "rebuilt").read_bytes(), mac.read_bytes())


def verify(tmp):
    mac = tmp / "omac"
    checked(HERE / "build.sh", mac)
    signed(mac)
    if DARWIN:
        Driver(tmp / "local", mac, BOOT / "seeds/oil-macos-arm64", None).verify()
        print("Verified native omac with signed apps, launched tests and CLI creation")
        return
    checked(MAC / "rebuild.sh", tmp / "compiler")
    compiler = tmp / "compiler/oil-cross"
    cross = tmp / "omac-cross"
    checked(HERE / "build.sh", "--cross", cross)
    runner = None
    if platform.machine() == "aarch64":
        runner = []
    elif os.environ.get("QEMU_AARCH64"):
        runner = [str(Path(os.environ["QEMU_AARCH64"]).resolve())]
    Driver(tmp / "cross", cross, compiler, runner, cross=True).verify()
    print("Verified Linux omac cross builds, signed seed parity, pins, privacy, checks and bounds")
    if runner is None:
        print("SKIP omac execution (set QEMU_AARCH64 on Linux x64)")
        return
    selfhost(tmp, runner, mac)
    print("Reproduced omac byte for byte with the Darwin seed under the Linux ARM64 adapter")
    Driver(tmp / "adapted", mac, compiler, runner).verify()
    for obj in (tmp / "cross").glob("*.o"):
        expect(obj.read_bytes(), (tmp / "adapted" / obj.name).read_bytes())
    print("Ran Darwin omac and its signed apps, tests and CLI starter with the Linux ARM64 adapter")


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory).resolve())
