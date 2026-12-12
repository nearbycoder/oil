"""Verify cross-generation, target diagnostics and Linux-hosted instruction behavior."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

from inspect_image import SYSCALLS, expect, verify_image, verify_layout, verify_signature
from linux_harness import executable, execute

TESTS = Path("../../tests")


def run(command):
    return subprocess.run(command, capture_output=True, timeout=60)


class Suite:
    def __init__(self, tmp, host, emulator):
        self.tmp = tmp
        self.compilers = [[tmp / "compiler/oil-macos-x64"]]
        if emulator:
            self.compilers.append([emulator, tmp / "other"])
        self.linux_generators = len(self.compilers)
        self.runner = [] if host == "x64" else ([emulator] if emulator else None)
        self.built = self.ran = self.rejected = 0

    def source(self, text):
        path = self.tmp / 'test "source" λ.oil'
        path.write_text(text, encoding="utf8")
        return path

    def build(self, name, *sources):
        image = self.tmp / name
        for i, compiler in enumerate(self.compilers):
            out = image if i == 0 else self.tmp / f"guest-{i}-{name}"
            result = run([*compiler, "build", *sources, "-o", out])
            expect((result.returncode, result.stdout, result.stderr), (0, b"", b""))
            if i:
                expect(out.read_bytes(), image.read_bytes())
        data = image.read_bytes()
        verify_image(data)
        result = run([*self.compilers[0], "check", "--json", *sources])
        expect((result.returncode, result.stderr), (0, b""))
        report = json.loads(result.stdout)
        expect((report["schema"], report["ok"], report["diagnostics"], report["imageBytes"]),
               ("oil.check.v1", True, [], len(data)))
        self.built += 1
        return data

    def case(self, data, stdout=b"", *, status=0, stderr=b"", **kwargs):
        if self.runner is not None:
            actual = execute(self.tmp, self.runner, data, **kwargs)
            expect(actual, (status, stdout, stderr))
            self.ran += 1
            return actual[1]

    def reject(self, path, message, *, origin=None, errno=None):
        out = self.tmp / "invalid"
        source = origin or path
        reference = None
        for compiler in self.compilers:
            result = run([*compiler, "build", path, "-o", out])
            if (result.returncode != 2 or result.stdout or message.encode() not in result.stderr
                    or out.exists()):
                raise ValueError(f"{path}: expected {message}, got {result}")
            plain = result.stderr
            result = run([*compiler, "check", path, "--json"])
            expect((result.returncode, result.stderr), (2, b""))
            if reference is None:
                reference = plain, result.stdout
            expect((plain, result.stdout), reference)
            report = json.loads(result.stdout)
            expect((report["schema"], report["ok"]), ("oil.check.v1", False))
            issue, = report["diagnostics"]
            expect(issue["file"], str(source))
            if errno is not None:
                expect(issue["errno"], errno)
            limit = source.stat().st_size if source.exists() else 0
            if message not in issue["message"] or not 0 <= issue["byte"] <= limit:
                raise ValueError(f"{path}: expected {message}, got {issue}")
        self.rejected += 1


def self_build(s):
    def sources(root):
        return (root / "shared.oil", root / "after.oil", Path("../macos/sha256.oil").resolve(),
                Path("runtime.oil").resolve(), Path("x64.oil").resolve())

    root = s.tmp.resolve() / "compiler"
    oil = Path("../../oil.oil").resolve()
    tools = {"prepare": Path("../macos/prepare.oil").resolve(),
             "specialize": Path("specialize.oil").resolve()}
    original = s.build("intel", *sources(root))
    expect(original, (root / "oil-macos-x64.macho").read_bytes())
    expected = {name: s.build(f"intel-{name}", src) for name, src in tools.items()}
    linux = s.build("intel-linux", oil)
    if s.runner is None:
        return

    # Start each generation from Oil sources, including both preparation
    # tools. Only the disposable ELF copies have adapted system calls.
    def rebuild(compiler, inputs, out, reference, mode="normal"):
        s.case(compiler, args=("build", *inputs, "-o", out), mode=mode)
        data = out.read_bytes()
        verify_image(data)
        expect(out.stat().st_mode & 0o777, 0o755)
        expect(data, reference)
        return data

    compiler = original
    for mode in ("normal", "retry"):
        stage = root / mode
        stage.mkdir()
        built = {name: rebuild(compiler, [src], stage / name, expected[name], mode)
                 for name, src in tools.items()}
        before, after = stage / "before.oil", stage / "after.oil"
        s.case(built["prepare"], args=(oil, before, after), mode=mode)
        for path in (before, after):
            expect(path.read_bytes(), (root / path.name).read_bytes())
        shared = s.case(built["specialize"], (root / "shared.oil").read_bytes(),
                        args=(before,), cwd=Path.cwd(), mode=mode)
        (stage / "shared.oil").write_bytes(shared)
        compiler = rebuild(compiler, sources(stage), stage / "intel", original, mode)

    # The unmodified Linux driver also exercises packed_copy and packed_mask
    # when writing maps. Compare both outputs to fresh Linux builds.
    cross = rebuild(compiler, [oil], root / "linux-cross", linux)

    def command(path, cpu):
        return ("build", "--map", path.with_suffix(".map"), oil, "-o", path, "--target", cpu)

    for cpu in ("linux-x64", "linux-arm64"):
        ref, out = root / f"{cpu}-ref", root / f"{cpu}-test"
        run([s.tmp / "stage", *command(ref, cpu)]).check_returncode()
        s.case(cross, args=command(out, cpu))
        expect(out.read_bytes(), ref.read_bytes())
        expect(out.with_suffix(".map").read_bytes(), ref.with_suffix(".map").read_bytes())

    # Run the entire corpus and every rejection through this last compiler too.
    s.compilers.append([*s.runner, executable(root / "hosted", compiler)])
    print("Two identical Intel compiler rebuilds with adapted Linux system calls")
    print("Reproduced Linux x64 and ARM64 executables and maps from bootstrap/oil.oil")


def must_fail(check, data, position):
    try:
        check(data)
    except ValueError:
        return
    raise ValueError(f"{check.__name__} accepted damage at {position}")


def verify_damage(data):
    pool, text, uuid_at, signature, size = verify_layout(data)

    def signature_only(damaged):
        verify_signature(damaged, text, uuid_at, signature, size)

    # Validate the structure and the signature independently. A broken
    # address must fail even when page hashes are not consulted.
    traps = [site + 5 for site in SYSCALLS]
    for pos in (0, 4, 8, 20, 36, 216, 368, 376, 448, 512, 600, 784, 880, 1023, 1024, 1052,
                1057, 1122, *SYSCALLS, *traps, text - 1, text + 12, text + 52, signature - 1):
        damaged = bytearray(data)
        damaged[pos] ^= 1
        must_fail(verify_layout, damaged, pos)
        must_fail(signature_only, damaged, pos)
    for pos in (uuid_at, pool + 1, signature, signature + 112, signature + 128, len(data) - 1):
        damaged = bytearray(data)
        damaged[pos] ^= 1
        must_fail(signature_only, damaged, pos)
    for invalid in (data[:-1], data + b"\0", data[:1024]):
        must_fail(verify_image, invalid, len(invalid))


def samples(s):
    image = s.build("hello", "hello.oil")
    answer = b"Oil on macOS x64\nAnswer 42\n"
    s.case(image, answer)
    s.case(image, answer, mode="retry")
    s.case(image, status=2, mode="zero")
    s.case(image, status=2, mode="error")
    pool, _ = verify_image(image)
    # The forward product() call restarts main. Its provisional strings
    # must have been discarded along with the provisional instructions.
    literals = b"\0Oil on macOS x64\0Answer \0"
    expect(image[pool:pool + len(literals)], literals)
    expect(b"\x48\x0f\xaf" in image[1024:pool], True)  # imulq
    verify_damage(image)

    hello = s.tmp / "hello"
    bad = s.source("fn take(x:u64)->u64{x}\nfn main()->unit{let y=take(false);}")
    for i, compiler in enumerate(s.compilers):
        result = run([*compiler, "hello.oil", "-o", hello])
        expect((result.returncode, result.stdout, hello.read_bytes()), (2, b"", image))
        other = s.tmp / f"repeated-{i}"
        run([*compiler, "hello.oil", "-o", other]).check_returncode()
        expect(other.read_bytes(), image)
        result = run([*compiler, "check", "--json", "--detail", bad])
        expect((result.returncode, result.stderr), (2, b""))
        issue, = json.loads(result.stdout)["diagnostics"]
        expect((issue["code"], issue["callee"], issue["line"], issue["parameter"]),
               ("call.type", "take", 2, "x"))
    if shutil.which("llvm-objdump"):
        decoded = run(["llvm-objdump", "--macho", "--private-headers", "--exports-trie", "-d", hello])
        decoded.check_returncode()
        for marker in (b"X86_64", b"LC_MAIN", b"LC_CODE_SIGNATURE", b"_main", b"__mh_execute_header",
                       b"syscall", b"imulq", b"%rip"):
            expect(marker in decoded.stdout, True)
        print("LLVM decoded the Mach-O commands, exports and x64 instructions")

    s.case(s.build("args", "../macos/args.oil"), b"hello world\n\nlast\n",
           args=("hello world", "", "last"), status=3)
    s.case(s.build("modules", "../../../examples/modules/main.oil"), b"100\n")
    s.case(s.build("smoke", "../../smoke.oil"), b"42\nOil\n", args=("test",))
    binary = bytes(range(256)) * 16
    s.case(s.build("bytes", TESTS / "targets/bytes.oil"), binary[::-1] + binary[:1], stdin=binary)
    for name in ("mirror", "stream", "packed-stream"):
        data = binary if name == "mirror" else binary * 16 + b"tail"
        program = s.build(name, f"../macos/{name}.oil")
        s.case(program, data, stdin=data)
        s.case(program, data, stdin=data, mode="retry")
        s.case(program, status=2, mode="error")
    wc = s.build("wc", "../macos/wc.oil", "../macos/counts.oil")
    s.case(wc, b"2 3 5012\n", stdin=b"0" * 5000 + b"\nnext word\0\n", mode="retry")

    memory = s.build("workspace", "workspace.oil")
    expected = (b"0\n18446744073709551615\n18446744073709551615\n42\n42\n42\n"
                b"err 34\nerr 34\nerr 22\n72057594037927935\n0\n" + b"err 22\n" * 5 + b"11\n")
    s.case(memory, expected, stderr=b"diagnostic\n", mode="retry")
    for arg in ("cell", "store", "get", "byte", "word", "put", "write", "large"):
        s.case(memory, status=2, args=(arg,))


def imports(s):
    folder = s.tmp / 'imports "λ"'
    folder.mkdir()
    main, leaf = folder / "main.oil", folder / "leaf.oil"
    s.reject(main, "cannot open input", errno=2)
    main.write_bytes(b"use leaf; fn main()->unit needs{stdout}{print(value())}")
    s.reject(main, "cannot open import", origin=leaf, errno=2)
    leaf.symlink_to(main.name)
    s.reject(main, "symlink import")
    leaf.unlink()
    leaf.mkdir()
    s.reject(main, "expected regular import file")
    leaf.rmdir()
    leaf.write_bytes(b"use main;")
    s.reject(main, "cyclic import", origin=leaf)
    leaf.write_bytes(b"fn value()->u64{missing}")
    s.reject(main, "unknown binding", origin=leaf)
    leaf.write_bytes(b"fn value()->u64{42}")
    s.case(s.build("imported", main), b"42\n")


def invalid_calls(s, signatures, *, fs=False):
    effects = "native,fs" if fs else "native"
    incomplete = ("native", "fs") if fs else ("stderr",)
    for name, args in signatures:
        for provided in incomplete:
            s.reject(s.source(f'fn main()->unit needs{{{provided}}}{{let v={name}({args});}}'),
                     "missing effect")
        params = args.split(",") if args else []
        invalid = [params + ["1"]]
        if params:
            invalid.append(params[:-1])
        for i, param in enumerate(params):
            wrong = "false" if param.isdecimal() else "1"
            invalid.append(params[:i] + [wrong] + params[i + 1:])
        for values in invalid:
            call = f'{name}({",".join(values)})'
            s.reject(s.source(f'fn main()->unit needs{{{effects}}}{{let v={call};}}'),
                     "invalid arguments")


def workspace_bytes(s):
    snapshots = s.build("snapshots", "../../snapshots.oil")
    s.case(snapshots, b"key\nbey\n255\n1\n8388597\n", stdin=b"key")
    for data in (b"ke\0", b"ke"):  # NUL and the EOF sentinel (256)
        s.case(snapshots, stdin=data, status=2)
    s.case(snapshots, b"0\n", args=("fill",))
    for op in ("range", "start", "length", "full"):
        s.case(snapshots, status=2, args=(op,))

    image = s.build("workspace-bytes", "bytes.oil")
    s.case(image, "λ\nxy\n".encode(), args=("copy", "λ"))
    s.case(image, args=("all",))
    for op in ("wide", "key", "start", "length", "end", "mask", "mask-key",
               "mask-end", "dest", "src", "count"):
        s.case(image, status=2, args=(op,))
    s.case(image, status=2, stderr=b"failed 0\n", args=("default", "failed"))
    number = b" 18446744073709551615\n"
    s.case(image, stderr=number, args=("zero",))
    args = ("status", "nested diagnostic")
    s.case(image, status=3, stderr=b"nested diagnostic" + number, args=args, mode="retry")
    for mode, prefix in (("error", b""), ("zero", b""), ("partial", b"nested ")):
        s.case(image, status=2, stderr=prefix, args=args, mode=mode)
    # The message succeeds but the space, number and LF fail.
    s.case(image, status=2, stderr=b"short", args=("status", "short"), mode="partial")

    invalid_calls(s, [("bytes_to_cells", '"x",0,1'), ("bytes_from_cells", "0,1"),
                      ("bytes_remaining", ""), ("packed_find", "0,1,255"),
                      ("packed_mask", "0,1,255"), ("packed_copy", "0,1,2"),
                      ("fault", '"x",0'), ("fault_status", '"x",0,5')])


def files(s):
    image = s.build("files", "files.oil")
    io = Path("../macos/tests/io")
    stat = s.build("stat", io / "stat.oil")
    redirect = s.build("redirect", io / "redirect.oil")
    invalid_calls(s, [("file_read", '"x",0,1'), ("file_write_new", '"x",0,1'),
                      ("file_info", '"x",0,false'), ("redirect_input", '"x"'),
                      ("redirect", '"x",1')], fs=True)
    if s.runner is None:
        return

    folder = s.tmp.resolve() / "files λ"
    folder.mkdir()
    missing, empty, src = (folder / name for name in ("absent", "empty", "data file"))
    binary = bytes(range(256)) * 16 + b"\0"
    src.write_bytes(binary)
    s.case(image, args=("bounds", missing))
    expect(missing.exists(), False)
    cap = runpy.run_path(str(TESTS / "input/verify.py"))["cap_descriptors"]
    s.case(image, args=("empty", empty, src), preexec_fn=cap)
    expect((empty.read_bytes(), empty.stat().st_mode & 0o777), (b"", 0o600))

    for mode in ("normal", "retry"):
        dst = folder / mode
        s.case(image, b"4097\n", args=("read", src), mode=mode)
        s.case(image, b"4097\n", args=("write", dst), mode=mode)
        expect((dst.read_bytes(), dst.stat().st_mode & 0o777), (binary, 0o600))
    for n in (0, 3, 4096, 4098):
        src.write_bytes((binary + b"!")[:n])
        if n > 4097:
            s.case(image, status=27, args=("read", src), mode="retry")
        else:
            s.case(image, f"{n}\n".encode(), args=("read", src))

    # A failed close must neither hide a transfer error nor be retried.
    for mode, status, written in (("partial", 5, binary[:7]), ("close-error", 4, binary),
                                  ("zero", 5, b"")):
        dst = folder / mode
        s.case(image, status=status, args=("write", dst), mode=mode)
        expect(dst.read_bytes(), written)
    src.write_bytes(binary)
    s.case(image, status=5, args=("read", src), mode="partial")
    s.case(image, status=4, args=("read", src), mode="close-error")
    s.case(image, status=2, args=("read", missing))
    s.case(image, status=21, args=("read", folder))
    s.case(image, status=2, args=("write", missing / "child"))

    # An existing file, a symlink and a dangling symlink must all survive.
    link, dangling = folder / "link", folder / "dangling"
    link.symlink_to(src)
    dangling.symlink_to(missing)
    src.write_bytes(b"preserve\0me")
    for path in (src, link, dangling, folder):
        s.case(image, status=17, args=("write", path))
        for op in ("exe", "data"):
            s.case(redirect, status=2, args=(path, op), stdin=b"overwrite")
        expect(src.read_bytes(), b"preserve\0me")
        expect((link.readlink(), dangling.readlink(), missing.exists()), (src, missing, False))

    # Test all sixteen Oil fields and both directions of the follow flag.
    metadata = runpy.run_path(str(io / "verify.py"))["metadata"]
    os.utime(src, ns=(1_630_000_000_012_345_678, -123_456_789))
    for path, follow in ((src, False), (link, False), (link, True), (dangling, False), (folder, True)):
        fields = metadata(path, follow)
        fields[3] = (0xAB << 32) | 0xFEDCBA  # synthetic Darwin device in stat_adapter
        expected = b"".join(f"{n}\n".encode() for n in [*fields, 0x7FF])
        s.case(stat, expected, args=(path, "follow" if follow else "self"), mode="retry")
    s.case(stat, args=(src, "bounds", dangling))

    src.write_bytes(binary)
    s.case(image, b"0\n", args=("input", src, missing), stdin=b"A", mode="retry", preexec_fn=cap)
    s.case(image, b"65\n", args=("dup", src), stdin=b"A", mode="dup-error", preexec_fn=cap)
    s.case(redirect, binary, args=(src, "read"), mode="retry", preexec_fn=cap)
    s.case(redirect, binary, args=(src, "read"), preexec_fn=lambda: os.close(0))
    for mode in ("dup-error", "close-error"):
        s.case(redirect, status=2, args=(src, "read"), mode=mode)
    for op in ("invalid", "large", "read"):
        s.case(redirect, status=2, args=(missing, op))
        expect(missing.exists(), False)
    for op, permissions in (("exe", 0o755), ("data", 0o644)):
        dst = folder / op
        s.case(redirect, args=(dst, op), stdin=binary, mode="retry", preexec_fn=lambda: os.close(1))
        expect((dst.read_bytes(), dst.stat().st_mode & 0o777), (binary, permissions))

    # Give every page a distinct pattern so a repeated page is observable.
    payload = b"".join(i.to_bytes(2, "little") * 2048 for i in range(1024))
    src.write_bytes(payload)
    dst = folder / "full copy"
    s.case(image, b"65\n4194304\n0\n", args=("copy", src, dst), stdin=b"A\0")
    expect(dst.read_bytes(), payload)
    with src.open("ab") as stream:
        stream.write(b"\0")
    s.case(image, b"65\n", status=27, args=("copy", src, missing), stdin=b"A\0")
    expect(missing.exists(), False)


def corpus(s):
    programs, failures = runpy.run_path(str(TESTS / "portable/verify.py"))["cases"]("macos-x64")
    for name, expected in programs.items():
        s.case(s.build(name, TESTS / f"portable/{name}.oil"), expected, mode="retry")
    for reason, text in failures:
        s.reject(s.source(text + " fn main()->unit{}"), reason)

    # Reuse fixed stdout files, negative manifests and the generators for
    # all 256 generic substitutions and 510 record update combinations.
    shared = runpy.run_path(str(TESTS / "generics/verify.py"))
    matrices = {"generics": shared["matrix"],
                "updates": runpy.run_path(str(TESTS / "updates/verify.py"))["subsets"]}
    for group in ("labeled", "generics", "typed", "parametric", "variants", "updates"):
        accepted, rejected = shared["cases"](s.tmp, TESTS / group, matrices.get(group))
        for i, (path, expected) in enumerate(accepted.items()):
            s.case(s.build(f"{group}-{i}", path), expected)
        for path, message in rejected.items():
            s.reject(path, message)


def boundaries(s):
    source = s.source(r'''
fn main() -> unit needs { stdout, args, native } {
    print("λ\t\"\\\r\n");
    print(len(arg(18446744073709551615)));
    print(is_arm64());
    print(count_ones(18446744073709551615));
    print(leading_zeros(0));
    print(trailing_zeros(0));
    print(wrap_sub(0, 1));
    print(sat_add(18446744073709551615, 1));
    print(sat_sub(1, 2));
    print(18446744073709551615 / 97);
    print(18446744073709551615 % 97);
    print(18446744073709551615 ^ 1);
    quit(513)
}
fn quit(status: u64) -> unit needs { native } { process_exit(status) }
''')
    last = (1 << 64) - 1
    numbers = (0, 0, 64, 64, 64, last, last, 0, last // 97, last % 97, last ^ 1)
    expected = 'λ\t"\\\r\n\n'.encode() + b"".join(f"{n}\n".encode() for n in numbers)
    s.case(s.build("arithmetic", source), expected, status=1)
    for reason, text in [
        ("missing main", "fn other()->unit{}"),
        ("expected fn main", "fn main()->u64{0}"),
        ("models unavailable", "model Demo {}"),
        ("expected bytes or u64", "fn main()->unit needs{stdout}{print(false)}"),
        ("unknown function", 'fn main()->unit needs{native,fs}{let n=file_info_at(0,1,true);}'),
        ("unknown function", "fn main()->unit needs{native}{let n=pixel_load(1);}"),
        ("unknown function", 'fn main()->unit needs{env}{let p=env("PATH");}'),
        ("unsupported escape", r'fn main()->unit needs{stdout}{print("\q")}'),
        ("integer overflow", "fn main()->unit{let n=18446744073709551616;}"),
        ("invalid or oversized source", "fn main()->unit{}\0"),
        ("invalid or oversized source", "//" + "a" * ((1 << 22) - 1)),
    ]:
        s.reject(s.source(text), reason)

    # One shared empty string, and one trailing NUL for each user literal.
    head = 'fn main()->unit needs{stdout}{'
    for n in (14999, 15000):
        source = s.source(head + 'write("");' * n + '}')
        if n == 14999:
            s.case(s.build("many", source))
        else:
            s.reject(source, "too many macOS string literals")
    payload = "a" * ((1 << 20) - 2)
    # The flat image reaches into packed code storage here. Conversion must
    # finish reading the code before copying that part of the constant pool.
    large = head + "if false {" + "print(1);" * 60000 + "};"
    program = s.build("long", s.source(large + f'print(len("{payload}"))}}'))
    if len(program) < 1900000:
        raise ValueError("large image did not reach the packed code area")
    s.case(program, b"1048574\n")
    s.reject(s.source(head + f'write("{payload}x")}}'), "macOS constant data too large")
    s.reject(s.source(head + "print(1);" * 71000 + "}"), "macOS code too large")


if __name__ == "__main__":
    suite = Suite(Path(sys.argv[1]), *sys.argv[2:])
    self_build(suite)
    samples(suite)
    imports(suite)
    workspace_bytes(suite)
    files(suite)
    corpus(suite)
    boundaries(suite)
    print(f"Verified {suite.built} signed images and {suite.rejected} rejections "
          f"with {suite.linux_generators} Linux generator(s)")
    if suite.runner is not None:
        print(f"Passed {suite.ran} Linux x64 harness runs with adapted system calls")
    else:
        print("SKIP instruction execution (set QEMU_X86_64)")
    print("macOS execution requires a separate Mac test")
