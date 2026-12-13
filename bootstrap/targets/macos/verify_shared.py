"""Compare the Darwin backend against the standard Linux backend."""
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import json
import shutil

from native_suite import Bundle, test_environment
from verify import expect, verify_image, verify_sha, verify_tampering
import verify_private


# Insert a full 16 KiB page for syscall adapters, preserving every relative
# address and the distance from the original instruction stream to __bss.
FUNCTION = 16384 + 1024


def branch(start, end, link=False):
    return (0x94000000 if link else 0x14000000) | (((end - start) // 4) & 0x3FFFFFF)


def stat_adapter():
    # Require Darwin AT_FDCWD (-2) and flags 0 or AT_SYMLINK_NOFOLLOW
    # (0x20). Linux newfstatat uses -100, 0x100 and a private 128-byte stat.
    return [
        0xB100081F, 0x54000061, 0xF27AF87F, 0x54000040, 0xD4200000,
        0x92800C60, 0xD37DF063, 0xAA0203E4,  # save Darwin stat address in x4
        0xD10203FF, 0x910003E2, 0xD28009E8, 0xD4000001, 0xB50002C0,  # skip copies on error
        # Linux ARM64 stat -> user64_stat64. Use the same synthetic Darwin
        # device as the x64 adapter, independent of Linux device encoding.
        0x529B9745, 0x72B57FC5, 0xB9000085,  # dev 0xabfedcba
        0x29421BE5, 0x79000885, 0x79000C86,  # mode, nlink
        0xF94007E5, 0xF9000485, 0xF9400FE5, 0xF9000885,  # ino, uid/gid
        0xA9449BE5, 0xA9021885, 0xA9459BE5, 0xA9031885,  # atime, mtime
        0xA9469BE5, 0xA9041885, 0xF9401BE5, 0xF94023E6, 0xA9061885,  # ctime, size, blocks
        0xB9403BE5, 0xB9007085, 0x910203FF,  # blksize, release Linux stat
    ]


def route_io(image, end, mode, *, extra=None):
    # Translate Darwin syscall numbers to Linux ARM64. Share the code that
    # sets Darwin's carry flag on error and returns via x16, leaving the
    # generated code's link register untouched.
    numbers = {3: 63, 4: 64, 5: 56, 6: 57, 90: 24, 92: 25, 199: 62}
    stub = 448
    syscall = stub
    common = [0xD4000001, 0xF100001F, 0x5400006B, 0xAB1F03FF, 0x14000003,
              0xCB0003E0, 0xEB00001F, 0xD61F0200]
    struct.pack_into(f"<{len(common)}I", image, stub, *common)
    stub += 4 * len(common)
    for site in range(FUNCTION, end, 4):
        if struct.unpack_from("<I", image, site)[0] != 0xD4001001:
            continue
        load, = struct.unpack_from("<I", image, site - 4)
        expect(load & 0xFFE0001F, 0xD2800010)  # mov x16, #number
        number = (load >> 5) & 0xFFFF
        struct.pack_into("<I", image, site, branch(site, stub))
        resume = site + 4
        words = []
        if mode == "error":
            words += [0xD28000A0, 0xEB00001F]  # EIO with carry set
        elif mode == "denied":
            words += [0xD28001A0, 0xEB00001F]  # EACCES with carry set
        elif mode == "zero" and number in (3, 4):
            words += [0xD2800000, 0xAB1F03FF]
        else:
            if mode == "retry" and number != 6:
                # Interrupt the first retryable call. Limit reads and writes
                # to seven bytes without truncating descriptor arguments.
                words += [0xB50000B1, 0xD2800031, 0xD2800080, 0xEB00001F,
                          branch(stub + 16, site + 4)]
                if number in (3, 4):
                    words += [0xD28000E8, 0xEB08005F, 0x9A889042]
            if number == 5:
                # open -> openat(AT_FDCWD, path, flags, mode). Transfer
                # mode before replacing x2. Output adds WRONLY|CREAT|EXCL.
                words += [0xAA0203E3, 0xF240003F, 0xD2A00102, 0xAA0003E1,
                          0x92800C60, 0xF2802002, 0x54000040, 0xF2803822]
            elif number == 90:
                words += [0xD2800002]  # dup2 -> dup3 with flags = 0
            elif number == 92:
                # Translate F_DUPFD_CLOEXEC (67 -> 1030), keep F_GETFL.
                words += [0xF1010C3F, 0x54000041, 0xD28080C1]
            if number == 470:
                words += stat_adapter()
                resume = syscall + 4  # already called Linux, share the carry conversion
            elif extra and number in extra:
                # Driver-specific stubs return a Linux result in x0.
                words += extra[number]
                resume = syscall + 4
            else:
                words.append(0xD2800008 | (numbers[number] << 5))
                resume = syscall
            delta = site + 4 - (stub + len(words) * 4)
            words.append(0x10000010 | ((delta // 4) << 5))  # adr x16, return
        words.append(branch(stub + len(words) * 4, resume))
        if stub + len(words) * 4 > FUNCTION:
            raise ValueError("test stub space exhausted")
        struct.pack_into(f"<{len(words)}I", image, stub, *words)
        stub += len(words) * 4


def execute(tmp, runner, image, args=(), data=b"", mode="normal", *, pixels=False, router=route_io,
            env=None, timeout=None):
    # Run the exact entry code with the Darwin main(argc, argv, envp) calling
    # convention inside a disposable Linux ARM64 executable.
    end, constants = verify_image(image, pixels=pixels)
    base, entry, function = 0x400000, 192, FUNCTION
    test = bytearray(function) + image[1024:end + len(constants)]
    end += function - 1024
    struct.pack_into("<16sHHIQQQIHHHHHH", test, 0, b"\x7fELF\x02\x01\x01", 2, 183,
                     1, base + entry, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    struct.pack_into("<IIQQQQQQ", test, 64, 1, 5, 0, base, base, len(test), len(test), 16384)
    workspace = base + (len(test) + 16383) // 16384 * 16384
    memory = 0x6C04000 if pixels else 0x2C04000
    struct.pack_into("<IIQQQQQQ", test, 120, 1, 6, 0, workspace, workspace, 0, memory, 16384)
    # Seed the Apple-reserved x18 and callee-saved x19..x28 with distinct
    # markers and x29 with the entry sp. Fail with 254 on any corruption,
    # including when process_exit unwinds a nested call.
    words = [0xF94003E0, 0x910023E1, 0xD2800011, 0x910003FD]
    words += [0x8B000C22, 0x91002042]  # x2 = argv + 8 * (argc + 1)
    for reg in range(18, 29):
        words.append(0xD2800000 | (reg << 5) | reg)
    words.append(branch(entry + 4 * len(words), function, True))
    for reg in range(18, 29):
        words += [0xF100001F | (reg << 10) | (reg << 5), 0x54000040, 0xD2801FC0]
    words += [0xEB3D63FF, 0x54000040, 0xD2801FC0, 0xD2800BA8, 0xD4000001]
    if entry + len(words) * 4 > 448:
        raise ValueError("test entry space exhausted")
    struct.pack_into(f"<{len(words)}I", test, entry, *words)
    router(test, end, mode)
    path = tmp / "arm-main"
    path.write_bytes(test)
    path.chmod(0o700)
    return subprocess.run([*runner, path, *args], input=data, capture_output=True,
                          env=test_environment() if env is None else env,
                          timeout=timeout or (60 if pixels else 10))


def verify_pixel_program(bundle, tmp, arch, runner, command, seed, source, output, flags=()):
    native = tmp / f"{source.stem}-reference-{arch}"
    apple = tmp / f"{source.stem}-target-{arch}"
    subprocess.run([*seed, "build", source, "-o", native], check=True, timeout=15)
    subprocess.run([*command, "build", source, "-o", apple], check=True, timeout=15)
    image = apple.read_bytes()
    verify_image(image, pixels=True)
    other = tmp / f"{source.stem}-target-{'x64' if arch == 'arm64' else 'arm64'}"
    if other.exists():
        expect(other.read_bytes(), image)
    for flag in ("", *flags):
        args = (flag,) if flag else ()
        expected = (2, b"", b"") if flag else (0, output, b"")
        bundle.add(apple, expected[0], args, expected[1])
        actual = subprocess.run([*runner, native, *args], capture_output=True, timeout=60)
        expect((actual.returncode, actual.stdout, actual.stderr), expected)
        if arch == "arm64":
            actual = execute(tmp, runner, image, args=args, pixels=True)
            expect((actual.returncode, actual.stdout, actual.stderr), expected)


def verify_pixels(bundle, tmp, arch, runner, command, seed):
    # The Linux example checks every pixel, the cell workspace and snapshots.
    verify_pixel_program(bundle, tmp, arch, runner, command, seed, Path("../../tests/targets/pixels.oil"),
                         b"A\n16777216\n", ("load", "store", "huge", "huge-store", "color", "cell"))
    # Fill both arenas to their final byte and keep a marker at pixel
    # zero. An overlap at either edge of the capture buffer is observable.
    source = tmp / "arenas.oil"
    source.write_text("""
fn count(r: result) -> u64 needs { native } {
    match r { ok(n) { n } err(e) { let failed = fault("unexpected errno", e); 0 } }
}
fn main() -> unit needs { native, stdout } {
    for i in range(4095) { let put = put_cell(i, 65); };
    for i in range(2047) { let snapshot = bytes_from_cells(0, 4095); };
    let final = bytes_from_cells(0, 4095);
    let color = pixel_store(0, 4294967295);
    let mark = packed_set(4194303, 251);
    let started = count(capture_begin(0, 4194304));
    let sent = count(packed_write(0, 4194304));
    print(count(capture_end()));
    print(cell(4194303));
    print(len(final));
    print(pixel_load(0))
}
""")
    verify_pixel_program(bundle, tmp, arch, runner, command, seed, source, b"4194304\n251\n4095\n4294967295\n")


def verify_checks(tmp, seed, command):
    broken = tmp / 'bad "file" 💧.oil'
    broken.write_bytes(b'fn main()->unit {\n  let n:u64=true;\n}')
    for sources, status in [
        (["counts.oil", "wc.oil"], 0),
        (["hello.oil"], 0),
        (["../../tests/targets/pixels.oil"], 0),
        (["counts.oil", broken], 2),
        ([broken], 2),
        (["counts.oil", tmp / "missing.oil"], 2),
    ]:
        for args in (["--json", *sources], [*sources, "--json"]):
            expected = subprocess.run([*seed, "check", *args], capture_output=True, timeout=10)
            actual = subprocess.run([*command, "check", *args], capture_output=True, timeout=10)
            expect((actual.returncode, actual.stderr), (status, b""))
            body = json.loads(actual.stdout)
            linux = json.loads(expected.stdout)
            if status == 0:
                # Token slots include target-specific runtime names. The Darwin
                # image includes the Mach-O headers, imports and ad hoc signature.
                expect(body["tokenSlots"] > body["tokens"], True)
                image = tmp / "budget.macho"
                subprocess.run([*command, "build", *sources, "-o", image], check=True, timeout=15)
                expect(body["imageBytes"], image.stat().st_size)
                image.unlink()
                for key in ("imageBytes", "tokenSlots"):
                    linux[key] = body[key]
            expect(body, linux)
            expect((body["ok"], body["schema"]), (status == 0, "oil.check.v1"))
            if status:
                expect(body["diagnostics"][0]["file"], str(sources[-1]))
    checked = subprocess.run([*command, "check", "counts.oil", "wc.oil"],
                             capture_output=True, timeout=10)
    expect((checked.returncode, checked.stdout, checked.stderr), (0, b"", b""))
    # Darwin code generation must apply target limits even in check mode.
    broken.write_bytes(b'fn main()->unit{let x="' + b'a' * 1048576 + b'";}')
    result = subprocess.run([*command, "check", "--json", broken], capture_output=True, timeout=15)
    expect(result.returncode, 2)
    expect(json.loads(result.stdout)["diagnostics"][0]["message"], "macOS constant data too large")


def verify_imports(bundle, tmp, arch, runner, command):
    # The import traversal reuses storage for the literal pool. Check
    # both the runtime empty string and the first source literal.
    root = tmp / "root.oil"
    leaf = tmp / "leaf.oil"
    # The first forward call occurs after several complete declarations
    # and a literal in main. Re-emitting main must preserve earlier ADRs
    # and discard any duplicate literal or relocation from the first pass.
    prefix = ('use leaf; use leaf; fn left()->bytes{"<"} fn right()->bytes{">"}')
    main = ('fn main()->unit needs{stdout,args}{print(arg(0));write(left());'
            'write(label());write(" before ");write(later());print(right())}')
    later = 'fn later()->bytes{"after"}'
    root.write_text(prefix + main + later)
    leaf.write_text('fn label()->bytes{"imported"}')
    result = subprocess.check_output([*command, "check", "--json", root], timeout=10)
    report = json.loads(result)
    expect(report["count"], 5)
    expect(report["sourceBytes"], root.stat().st_size + leaf.stat().st_size + 1)
    for index, args in enumerate(([root], ["build", root], [root, leaf])):
        path = tmp / f"imports-{arch}-{index}"
        subprocess.run([*command, *args, "-o", path], check=True, timeout=15)
        if index == 0:
            image = path.read_bytes()
            verify_image(image)
            expect(len(image), report["imageBytes"])
        else:
            expect(path.read_bytes(), image)
    root.write_text(prefix + later + main)
    ordered = tmp / f"imports-ordered-{arch}"
    subprocess.run([*command, "build", root, "-o", ordered], check=True, timeout=15)
    expect(ordered.read_bytes(), image)
    other = tmp / f"imports-ordered-{'x64' if arch == 'arm64' else 'arm64'}"
    if other.exists():
        expect(other.read_bytes(), image)
    imported = b"\n<imported before after>\n"
    bundle.add(ordered, 0, stdout=imported)
    if arch == "arm64":
        actual = execute(tmp, runner, image)
        expect((actual.returncode, actual.stdout, actual.stderr), (0, imported, b""))
    leaf.write_text("use root;")
    failed = subprocess.run([*command, "check", root, "--json"], capture_output=True, timeout=10)
    expect(failed.returncode, 2)
    diagnostic = json.loads(failed.stdout)["diagnostics"][0]
    expect((diagnostic["file"], diagnostic["message"]), (str(leaf), "cyclic import"))


def verify_metadata(bundle, tmp, arch, runner, command):
    # Build the freestanding tool unchanged, including its packed path lookup
    # for --files0-from. The small wc.oil sample doesn't use that builtin.
    images = {}
    for name, sources in [
        ("owc", ["../../lib/streams/bulk.oil", "../../tools/owc/main.oil"]),
        ("paths", ["--must-use", "--strict-borrows", "tests/tools/cell-path.oil"]),
        ("stat", ["tests/io/stat.oil"]),
    ]:
        path = tmp / f"{name}-{arch}"
        subprocess.run([*command, "build", *sources, "-o", path], check=True, timeout=15)
        images[name] = path.read_bytes()
        verify_image(images[name])
        other = tmp / f"{name}-{'x64' if arch == 'arm64' else 'arm64'}"
        if other.exists():
            expect(other.read_bytes(), images[name])

    data = b"one\ntwo\0three\n" * 10000 + b"tail"
    for flag, count in [("-l", 20000), ("-c", len(data))]:
        output = f"{count}\n".encode()
        bundle.add(tmp / f"owc-{arch}", 0, (flag,), output, data)
        if arch == "arm64":
            result = execute(tmp, runner, images["owc"], (flag,), data)
            expect((result.returncode, result.stdout, result.stderr), (0, output, b""))
    if arch != "arm64":
        return

    source = tmp / "short"
    source.write_bytes(b"x" * 100 + b"\n")
    link = tmp / "link λ"
    link.symlink_to(source.name)
    # Check the adapter and all sixteen fields against the host filesystem.
    metadata = runpy.run_path("tests/io/verify.py")["metadata"]
    for follow in (False, True):
        fields = metadata(link, follow)
        fields[3] = (0xAB << 32) | 0xFEDCBA  # synthetic device in stat_adapter
        output = b"".join(f"{n}\n".encode() for n in [*fields, 0x7FF])
        args = (link, "follow" if follow else "self")
        result = execute(tmp, runner, images["stat"], args, mode="retry")
        expect((result.returncode, result.stdout, result.stderr), (0, output, b""))

    # Linux procfs makes owc take its regular-list metadata pass. Only
    # following the symlink gives a field width of three for 202 bytes.
    names = tmp / "names"
    names.write_bytes((bytes(link) + b"\0") * 2)
    output = (b"  1 " + bytes(link) + b"\n") * 2 + b"  2 total\n"
    for mode in ("normal", "retry"):
        result = execute(tmp, runner, images["paths"], (link,), mode=mode)
        expect((result.returncode, result.stdout, result.stderr), (0, b"", b""))
        result = execute(tmp, runner, images["owc"], ("-l", "--files0-from", names), mode=mode)
        expect((result.returncode, result.stdout, result.stderr), (0, output, b""))


def verify(tmp, arch, runner):
    command = [*runner, tmp / f"shared-{arch}"]
    seed = [*runner, f"../../seeds/oil-linux-{arch}"]
    verify_sha(tmp, [*runner, tmp / f"sha-{arch}"])
    verify_checks(tmp, seed, command)
    bundle = Bundle(tmp / "suite" if (tmp / "suite").exists() and not runner else None)
    verify_pixels(bundle, tmp, arch, runner, command, seed)
    verify_imports(bundle, tmp, arch, runner, command)
    verify_metadata(bundle, tmp, arch, runner, command)
    private = verify_private.verify(command, tmp / f"private-{arch}")
    bundle.add(private, 0, stdout=verify_private.OUTPUT, name="private-functions")
    if arch == "arm64":
        actual = execute(tmp, runner, private.read_bytes())
        expect((actual.returncode, actual.stdout, actual.stderr), (0, verify_private.OUTPUT, b""))
    # Reuse the independent byte oracle, including the randomized child
    # views and sentinels that detect writes outside a slice.
    slices, observations = runpy.run_path("../../tests/slices.py")["program"]()
    redirect = tmp / "input file"
    redirect.write_bytes(bytes(range(256)) * 16)
    cases = [
        (b'fn main()->unit needs{native}{let v=fault("failed",18446744073709551615);}',
         2, (), b"", b"", b"failed 18446744073709551615\n"),
        (b'fn main()->unit needs{native,stdout}{write("out");let v=fault("",0);}',
         2, (), b"out", b"", b" 0\n"),
        (b'fn fail(code:u64)->u64 needs{native}{fault_status("nested diagnostic",'
         b'18446744073709551615,code)}fn main()->unit needs{native,stdout}{print(fail(259))}',
         3, (), b"", b"", b"nested diagnostic 18446744073709551615\n"),
        (b'fn main()->unit needs{native,stdout}{let v=fault_status("",0,256);print(v)}',
         0, (), b"", b"", b" 0\n"),
        (b'fn main()->unit needs{native,args}{let v=fault_status(arg(0),42,18446744073709551615);}',
         255, ("bad input",), b"", b"", b"bad input 42\n"),
        (b'fn report(s:bytes)->result needs{stderr}{write_error(s)}'
         b'fn main()->unit needs{native,args,stderr}{match report(arg(0)){'
         b'ok(n){process_exit(n)}err(e){process_exit(e)}}}',
         16, ("diagnostic: λ\n!",), b"", b"", b"diagnostic: \xce\xbb\n!",
         {"zero": 5, "error": 5, "denied": 13}),
        (b'fn main()->unit needs{stderr,stdout}{match write_error(""){'
         b'ok(n){print(n)}err(e){print(e)}};let d=write_error("extra");write("out")}',
         0, (), b"0\nout", b"", b"extra"),
        (b'fn main()->unit needs{native,stdout}{let v=packed_set(0,65);match packed_write(0,1){'
         b'ok(n){process_exit(n)}err(e){process_exit(e)}}}',
         1, (), b"A", b"", b"", {"zero": 5, "error": 5, "denied": 13}),
        # Reuse the full Linux capture test, including the 4 MiB limit,
        # overlapping sources, NUL bytes and rollback after overflow.
        (Path("../../tests/capture/main.oil").read_bytes(), 0, (),
         'before\n{"scene":18446744073709551615\nλ}\n0'.encode() + b"\0ABA\x01OK\nafter\n",
         b"", b"diagnostic"),
        (b'fn main()->unit needs{native,stdout}{let r=capture_begin(0,1);'
         b'write("x");let v=fault_status("captured",12,7);}',
         7, (), b"", b"", b"captured 12\n"),
        (b'fn main()->unit needs{native,stdout}{let mark=put_cell(0,999);'
         b'let r=capture_begin(0,0);match packed_write(0,33554432){'
         b'ok(n){if n!=33554432{process_exit(77)}}err(e){process_exit(e)}};'
         b'print("");match capture_end(){ok(n){process_exit(78)}err(e){print(e)}};'
         b'print(cell(0))}', 0, (), b"27\n999\n"),
        # An invalid redirect leaves both streams intact. Restoring stdin
        # must resume the original pipe at its shared position.
        (b'fn value(r:result)->u64 needs{native}{match r{ok(n){n}err(e){process_exit(99);0}}}'
         b'fn error(r:result)->u64 needs{native}{match r{ok(n){process_exit(88);0}err(e){e}}}'
         b'fn main()->unit needs{args,native,fs,stdin,stdout}{'
         b'print(error(stdin_restore()));print(value(stdin_save()));print(error(stdin_save()));'
         b'print(error(stdin_seek(0,1)));print(read_byte());print(value(redirect_input(arg(0))));'
         b'print(error(stdin_seek(9223372036854775808,0)));print(error(stdin_seek(0,3)));'
         b'print(value(stdin_seek(125,0)));print(error(redirect_input(arg(1))));'
         b'print(value(stdin_seek(130,1)));print(read_byte());print(value(stdin_seek(0,1)));'
         b'print(value(stdin_seek(0,2)));print(read_byte());print(value(stdin_seek(4294967297,0)));'
         b'print(value(stdin_restore()));print(read_byte());print(error(stdin_restore()))}',
         0, (redirect, tmp / "absent"),
         b"9\n0\n16\n29\n65\n0\n22\n22\n125\n2\n255\n255\n256\n4096\n256\n4294967297\n0\n0\n9\n",
         b"A\0"),
        (b'fn main()->unit needs{native,fs,stdin,stdout}{match stdin_save(){'
         b'ok(n){print(n)}err(e){process_exit(e)}}}', 0, (), b"0\n", b"", b"",
         {"error": 5, "denied": 13, "zero": 2}),
        (b'fn main()->unit needs{native,fs,args,stdout}{match redirect_input(arg(0)){'
         b'ok(n){print(n)}err(e){process_exit(e)}}}', 0, (redirect,), b"0\n", b"", b"",
         {"error": 5, "denied": 13, "zero": 2}),
        (b"fn main()->unit{}", 0),
        # verify_image requires the smaller data segment for a pure query.
        (b"fn main()->unit needs{stdout}{print(pixel_capacity())}", 0, (), b"16777216\n"),
        (Path("../../slices.oil").read_bytes(), 0, (), b"255\n255\nerror 34\n0\n"),
        (slices.encode(), 0, (), observations),
        (b"fn twice(u:u64)->u64{wrap_mul(u,2)}"
         b"fn main()->unit needs{native}{let x:u64=twice(21);process_exit(x)}", 42),
        (b"fn f(n:u64)->u64{if n!=0{65535/n}else{0}}"
         b"fn main()->unit needs{native}{process_exit(f(128))}", 255),
        (b"fn main()->unit needs{native}{let r=fold i in range(20) with n=0{wrap_add(n,i)};"
         b"process_exit(r)}", 190),
        (b"fn exit(n:u64)->unit needs{native}{process_exit(n)} "
         b"fn main()->unit needs{native}{for i in range(20){if i==11{exit(i)}}}", 11),
        (b"fn main()->unit needs{native}{let r=err(19);"
         b"match r{ok(v){process_exit(v)}err(e){process_exit(e)}}}", 19),
        (b'fn main()->unit needs{native}{let v:bytes="a\\tb\\nc";'
         b'process_exit(byte_or(v,3,0))}', 10),
        (b'fn main()->unit needs{native}{let a="";let b="x";let c="abc";'
         b'process_exit(if equal(c,"abc") && !equal(b,a) {len(c)} else {0})}', 3),
        (b'fn main()->unit needs{native}{process_exit(byte_or("",18446744073709551615,71))}', 71),
        (b'fn main()->unit needs{native}{let x="' + b'a'*70001 +
         b'"; process_exit(len(x))}', 70001 & 255),
        (b'fn main()->unit needs{native,args}{process_exit(argc())}', 3,
         ("alpha", "", "two words")),
        (b'fn main()->unit needs{native,args}{process_exit(len(arg(0)))}', 0),
        (Path("../../tests/input/environment.oil").read_bytes(), 0,
         ("OIL_TEST_AB", "OIL_TEST_", "oil_test_a", "OIL_TEST_A=a", "OIL_TEST_UNKNOWN"),
         b"present=longer\nabsent=\nabsent=\nabsent=\nabsent=\n"
         b"present=a=b \xce\xbb\npresent=\nabsent=\nabsent=\n"),
        (b'fn main()->unit needs{env,stdout}{let value=env("OIL_TEST_A");'
         b'if has_env("OIL_TEST_EMPTY"){print(value);print(len(env("OIL_TEST_EMPTY")))}}',
         0, (), b"a=b \xce\xbb\n0\n"),
        (b'fn main()->unit needs{native,args}{process_exit(len(arg(1)))}', 4,
         ("one", "💧")),
        (b'fn main()->unit needs{native,args}{process_exit(if equal(arg(0),"a b"){8}else{0})}',
         8, ("a b",)),
        (b'fn main()->unit needs{native,args}{process_exit(byte_or(arg(18446744073709551615),0,55))}',
         55, ("ignored",)),
        (b'fn main()->unit needs{stdout,args}{write("hello ");print(arg(0));print("")}',
         0, ("A B",), b"hello A B\n\n"),
        (b'fn main()->unit needs{stdout,native}{let a=emit_byte(0);let b=emit_byte(511);'
         b'print("ok");process_exit(7)}', 7, (), b"\0\xffok\n"),
        (b'fn main()->unit needs{stdout}{write("abcdefghijklmnopqrstuvwxyz")}',
         0, (), b"abcdefghijklmnopqrstuvwxyz"),
        (Path("args.oil").read_bytes(), 3, ("hello world", "", "last"), b"hello world\n\nlast\n"),
        (Path("hello.oil").read_bytes(), 0, (), b"Oil on Apple silicon\nAnswer 42\n"),
        (b'fn main()->unit needs{stdout}{write(0);write(" ");print(18446744073709551615)}',
         0, (), b"0 18446744073709551615\n"),
        (b'fn main()->unit needs{stdout}{for i in range(101){print(i)}}',
         0, (), b"".join(f"{i}\n".encode() for i in range(101))),
        (Path("mirror.oil").read_bytes(), 0, (), bytes(range(256)), bytes(range(256))),
        (Path("mirror.oil").read_bytes(), 0, (), b"", b""),
        (b'fn main()->unit needs{native,stdin,stdout}{print(read_byte());print(read_byte())}',
         0, (), b"0\n256\n", b"\0"),
        (b"fn main()->unit needs{native}{process_exit(257)}", 1),
        (b'fn main()->unit needs{stdout}{print("");write(0000);print(00123)}', 0, (), b"\n0123\n"),
        (b'// comment\nfn main()->unit needs{native,stdout}{\n'
         b'write("a\\tb\\rc\\n\\\\\\\""); // mid-body\nprint("//");process_exit(17)}',
         17, (), b'a\tb\rc\n\\"//\n'),
        ('fn main()->unit needs{stdout}{print("Oil 💧")}'.encode(), 0, (), "Oil 💧\n".encode()),
        (b'fn main()->unit needs{native,stdout}{print(cell(0));print(cell(4194303));'
         b'let n=put_cell(4194303,18446744073709551615);print(n);print(cell(4194303))}',
         0, (), b"0\n0\n18446744073709551615\n18446744073709551615\n"),
        (b'fn main()->unit needs{native}{while cell(0)<43{let a=put_cell(0,wrap_add(cell(0),1));};'
         b'process_exit(cell(0))}', 43),
        (b'fn main()->unit needs{native}{let v=cell(4194304);}', 2),
        (b'fn main()->unit needs{native}{let v=cell_i64(4194304);}', 2),
        (b'fn main()->unit needs{native}{let v=put_cell_i64(18446744073709551615,-1);}', 2),
        (b'fn main()->unit needs{native}{let v=put_cell(18446744073709551615,9);}', 2),
        (b'fn main()->unit needs{native,stdin,stdout}{let old=put_cell(4194303,888);'
         b'match read_cells(4194300,4){ok(n){print(n);print(cell(4194300));print(cell(4194301));'
         b'print(cell(4194303))}err(e){process_exit(2)}}}', 0, (), b"3\n0\n255\n888\n", b"\0\xff!"),
        (b'fn main()->unit needs{native,stdin}{match read_cells(0,4096){'
         b'ok(n){process_exit(n)}err(e){process_exit(e)}}}', 0),
        (b'fn main()->unit needs{native,stdout}{let x=put_cell(4194303,511);'
         b'let done=write_cells(4194302,2);process_exit(done)}', 0, (), b"\0\xff"),
        (b'fn main()->unit needs{native,stdout}{let done=write_cells(4194304,0);}', 0),
        (b'fn main()->unit needs{native,stdout}{let done=write_cells(4194303,2);}', 2),
        (b'fn main()->unit needs{native,stdout}{let done=write_cells(0,4097);}', 2),
        (b'fn main()->unit needs{native,stdout}{let done=write_cells(18446744073709551615,1);}', 2),
        (b'fn main()->unit needs{native,stdout}{print(bytes_remaining());let a=put_cell(0,65);'
         b'let s=bytes_from_cells(0,1);let b=put_cell(0,255);let t=bytes_from_cells(0,1);'
         b'let z=bytes_from_cells(4194304,0);print(s);print(t);print(len(z));print(bytes_remaining())}',
         0, (), b"8388608\nA\n\xff\n0\n8388603\n"),
        (b'fn main()->unit needs{native}{let v=bytes_from_cells(0,1);}', 2),
        (b'fn main()->unit needs{native}{let a=put_cell(0,256);let v=bytes_from_cells(0,1);}', 2),
        (b'fn main()->unit needs{native}{let v=bytes_from_cells(18446744073709551615,0);}', 2),
        (b'fn main()->unit needs{native}{let v=bytes_from_cells(4194303,2);}', 2),
        (b'fn main()->unit needs{args,native,stdout}{let s=put_cell(3,700);'
         b'match bytes_to_cells(arg(0),1,3){ok(n){print(n);print(cell(1));print(cell(2));'
         b'print(cell(3));print(bytes_from_cells(1,n))}err(e){process_exit(e)}}}',
         0, ("λ",), b"2\n206\n187\n700\n\xce\xbb\n"),
        (b'fn main()->unit needs{native,stdout}{match bytes_to_cells("hi",4194302,2){'
         b'ok(n){print(n);print(cell(4194303))}err(e){process_exit(e)}}}', 0, (), b"2\n105\n"),
        (b'fn main()->unit needs{native}{match bytes_to_cells("",4194304,0){'
         b'ok(n){process_exit(n)}err(e){process_exit(e)}}}', 0),
        (b'fn main()->unit needs{native,stdout}{for i in range(8){let v=packed_set(i,i);};'
         b'print(cell(0));print(packed_copy(1,0,8));print(packed_word(1));'
         b'print(packed_copy(0,1,8));print(cell(0));print(packed_copy(33554432,33554432,0));'
         b'print(packed_set(33554431,255));print(packed_get(33554431))}', 0, (),
         b"506097522914230528\n8\n506097522914230528\n8\n506097522914230528\n0\n255\n255\n"),
        (b'fn main()->unit needs{native,stdout}{print(packed_put_word(7,258));'
         b'print(packed_get(7));print(packed_get(8));print(packed_word(7));'
         b'print(packed_put_word(33554424,18446744073709551615));print(packed_get(33554431))}',
         0, (), b"258\n2\n1\n258\n18446744073709551615\n255\n"),
        (b'fn main()->unit needs{native,stdout}{yield_cpu();let a=packed_set(512,255);'
         b'let b=packed_set(513,7);let c=packed_set(514,255);let d=packed_set(515,0);'
         b'let t=packed_set(255,128);print(packed_remove(512,4,0));print(packed_get(512));'
         b'print(packed_get(513));print(packed_get(255))}', 0, (), b"2\n7\n0\n128\n"),
        (b'fn main()->unit needs{stdout}{print(count_ones(18446744073709551615));'
         b'print(count_ones(0));print(count_ones(129));print(trailing_zeros(0));'
         b'print(leading_zeros(1))}', 0, (), b"64\n0\n2\n64\n63\n"),
    ]
    for start, size, error in [(0, 0, 27), (0, 2, 27), (4194303, 2, 22),
                               (2**64 - 1, 0, 22), (1, 2**64 - 1, 22)]:
        cases.append((('fn main()->unit needs{native,stdout}{let mark=put_cell(0,555);'
                       f'match bytes_to_cells("abc",{start},{size})'
                       '{ok(n){process_exit(99)}err(e){print(e);print(cell(0));print(cell(1))}}}'
                       ).encode(), 0, (), f"{error}\n555\n0\n".encode()))
    for call in ["packed_get(33554432)", "packed_set(33554432,0)", "packed_set(0,256)",
                 "packed_word(33554425)", "packed_copy(0,33554432,1)",
                 "packed_put_word(33554425,1)", "packed_put_word(18446744073709551615,0)",
                 "packed_copy(18446744073709551615,0,2)", "packed_copy(0,0,18446744073709551615)"]:
        cases.append((f"fn main()->unit needs{{native}}{{let v={call};}}".encode(), 2))
    for call, status in [("packed_read(0,0)", 22), ("packed_read(33554431,2)", 22),
                         ("packed_read(18446744073709551615,8)", 22),
                         ("packed_write(33554432,0)", 0), ("packed_write(33554432,1)", 22),
                         ("packed_write(0,18446744073709551615)", 22)]:
        cases.append((f'fn main()->unit needs{{native,stdin,stdout}}{{match {call}'
                      '{ok(n){process_exit(n)}err(e){process_exit(e)}}}'.encode(), status))
    for data in (b"", bytes(range(256)) * 257 + b"\0"):
        cases.append((Path("packed-stream.oil").read_bytes(), 0, (), data, data))
    for call in ("packed_mask(0,65,0)", "packed_find(0,1,256)", "packed_find2(0,0,65536)",
                 "packed_count(1,18446744073709551615,0)", "packed_find_pair(33554431,1,0)",
                 "packed_pair_mask(33554431,1,0)", "packed_find_special(0,0,65536)"):
        cases.append((f"fn main()->unit needs{{native}}{{let v={call};}}".encode(), 2))
    cases.append((b'fn main()->unit needs{native,stdout}{for i in range(130){let b=packed_set(i,97);};'
                  b'let c=packed_set(63,98);let d=packed_set(119,255);print(packed_count(0,130,97));'
                  b'print(packed_find(1,100,98));print(packed_find2(70,50,65280));'
                  b'print(packed_find_special(71,59,0));print(packed_find_pair(0,129,25185));'
                  b'print(packed_pair_mask(0,64,24930));print(packed_mask(0,64,98));'
                  b'print(packed_pair_mask(33554432,0,99));print(packed_find_pair(33554432,0,1))}',
                  0, (), b"128\n63\n119\n119\n62\n9223372036854775808\n9223372036854775808\n0\n33554432\n"))
    # Fill the snapshot arena exactly, then attempt one additional terminator.
    for tail, status in [(b'process_exit(bytes_remaining())', 0),
                         (b'let v=bytes_from_cells(0,0);', 2)]:
        cases.append((b'fn main()->unit needs{native}{for i in range(4095){let a=put_cell(i,120);};'
                      b'for i in range(2048){let v=bytes_from_cells(0,4095);};' + tail + b'}', status))
    for data in (b"", bytes(range(256)) * 16, bytes(range(256)) * 33 + b"\0"):
        cases.append((Path("stream.oil").read_bytes(), 0, (), data, data))
    for start, count in [(0, 0), (0, 4097), (4194304, 1), (2**64 - 1, 2), (1, 2**64 - 1)]:
        cases.append((f'fn main()->unit needs{{native,stdin}}{{match read_cells({start},{count})'
                      '{ok(n){process_exit(n)}err(e){process_exit(e)}}}'.encode(), 22))
    for size in (15536, 15537, 65535):
        cases.append((b'fn main()->unit needs{stdout}{write("' + b'a' * size + b'")}',
                      0, (), b'a' * size))
    cases.extend([
        (b"fn main()->unit needs{stdout}{write(-2)}", 0, (), b"-2"),
        (Path("../../tests/signed-native/temperature.oil").read_bytes(), 0, (),
         b"-15\n5\n20\n-500\n500\n-9223372036854775807\n9223372036854775806\n"),
        (Path("../../tests/signed-native/coordinates.oil").read_bytes(), 0, (), b"-7\n-12\n"),
        (Path("../../../examples/variants.oil").read_bytes(), 0, (), b"true\nfalse\n"),
        (b"record Pair(lo:u64,hi:u64);fn upper(p:Pair,)->result{ok(p.hi)}"
         b"fn main()->unit needs{stdout}{let p=Pair(1,18446744073709551615,);"
         b"match upper(p){ok(n){print(n)}err(e){print(0)}}}", 0, (), b"18446744073709551615\n"),
    ])
    for i, (source, expected, *options) in enumerate(cases):
        args = options[0] if options else ()
        stdout = options[1] if len(options) > 1 else b""
        data = options[2] if len(options) > 2 else b""
        stderr = options[3] if len(options) > 3 else b""
        failures = options[4] if len(options) > 4 else {"zero": 2, "error": 2}
        src = tmp / "shared.oil"
        src.write_bytes(source)
        native = tmp / f"reference-{arch}-{i}"
        apple = tmp / f"target-{arch}-{i}"
        subprocess.run([*seed, "build", src, "-o", native], check=True, timeout=10)
        oracle = subprocess.run([*runner, native, *args], input=data, capture_output=True,
                                env=test_environment(), timeout=10)
        expect((oracle.returncode, oracle.stdout, oracle.stderr), (expected, stdout, stderr))
        subprocess.run([*command, src, "-o", apple], check=True, timeout=10)
        image = apple.read_bytes()
        start, pool = verify_image(image)
        bundle.add(apple, expected, args, stdout, data, stderr)
        if i == 0:
            verify_tampering(image)
        # Each ADR x0 must point inside the separate NUL-terminated pool.
        if pool:
            expect(pool[-1], 0)
            references = []
            for site in range(1024, start, 4):
                word, = struct.unpack_from("<I", image, site)
                if (word & 0x9F00001F) == 0x10000000:
                    delta = ((word >> 29) & 3) | (((word >> 5) & 0x7FFFF) << 2)
                    references.append(site + delta - start)
            expect(references, [0] + [j + 1 for j, c in enumerate(pool[:-1]) if c == 0])
        other = tmp / f"target-{'x64' if arch == 'arm64' else 'arm64'}-{i}"
        if other.exists():
            expect(image, other.read_bytes())
        if arch == "arm64":
            actual = execute(tmp, runner, image, args, data)
            expect((actual.returncode, actual.stdout, actual.stderr), (expected, stdout, stderr))
            if stdout or stderr:
                retried = execute(tmp, runner, image, args, data, mode="retry")
                expect((retried.returncode, retried.stdout, retried.stderr), (expected, stdout, stderr))
                for mode, status in failures.items():
                    if mode == "zero" and data:
                        continue  # zero bytes read signals EOF
                    failed = execute(tmp, runner, image, args, data, mode=mode)
                    expect((failed.returncode, failed.stdout, failed.stderr), (status, b"", b""))
    # Run the same checked-in packed workspace conformance program as
    # the Linux backend, without adapting any of its Oil source.
    packed = tmp / f"packed-{arch}"
    subprocess.run([*command, "build", "../../tests/packed/bytes.oil", "-o", packed], check=True)
    image = packed.read_bytes()
    verify_image(image)
    other = tmp / f"packed-{'x64' if arch == 'arm64' else 'arm64'}"
    if other.exists():
        expect(other.read_bytes(), image)
    flags = ("get", "word", "set", "value", "dynamic", "dest", "src", "count", "find",
             "pair", "mask", "byte", "tail", "last-pair", "last", "invalid-pair", "count-end",
             "bad-byte", "remove-past", "remove-wrap", "remove-table", "remove-left",
             "remove-right", "remove-alias", "wide-mask", "wide-count", "wide-symbol")
    for flag in ("", *flags):
        args = (flag,) if flag else ()
        data = b"" if flag else bytes(range(8))
        expected = (2, b"", b"") if flag else (0, bytes(range(7)) + b"\xff", b"")
        bundle.add(packed, expected[0], args, expected[1], data)
        if arch == "arm64":
            actual = execute(tmp, runner, image, args=args, data=data)
            expect((actual.returncode, actual.stdout, actual.stderr), expected)
    sources = ["counts.oil", "wc.oil"]
    native = tmp / f"counts-reference-{arch}"
    apple = tmp / f"counts-target-{arch}"
    subprocess.run([*seed, "build", *sources, "-o", native], check=True)
    subprocess.run([*command, "build", *sources, "-o", apple], check=True)
    shorthand = tmp / f"counts-shorthand-{arch}"
    subprocess.run([*command, *sources, "-o", shorthand], check=True)
    forward = tmp / f"counts-forward-{arch}"
    subprocess.run([*command, "check", *reversed(sources)], check=True)
    subprocess.run([*command, "build", *reversed(sources), "-o", forward], check=True)
    image = apple.read_bytes()
    verify_image(image)
    expect(shorthand.read_bytes(), image)
    expect(forward.read_bytes(), image)
    other = tmp / f"counts-target-{'x64' if arch == 'arm64' else 'arm64'}"
    if other.exists():
        expect(other.read_bytes(), image)
    for data in (b"", b"two words\n", b"a" * 4097 + b"\r\nlong\tword\0!"):
        expected = f"{data.count(bytes([10]))} {len(data.split())} {len(data)}\n".encode()
        bundle.add(apple, 0, stdout=expected, data=data, name="wc")
        actual = subprocess.run([*runner, native], input=data, capture_output=True, timeout=10)
        expect((actual.returncode, actual.stdout, actual.stderr), (0, expected, b""))
        if arch == "arm64":
            for mode in ("normal", "retry"):
                actual = execute(tmp, runner, image, data=data, mode=mode)
                expect((actual.returncode, actual.stdout, actual.stderr), (0, expected, b""))
    denied = tmp / "invalid"
    for options in [[], ["build"], ["build", "-o", denied], ["build", "wc.oil", "-o", denied]]:
        failed = subprocess.run([*command, *options], capture_output=True, timeout=10)
        expect((failed.returncode, denied.exists()), (2, False))
    src.write_bytes(b'fn main()->unit{other()}fn other()->unit{main()}')
    failed = subprocess.run([*command, src, "-o", denied], capture_output=True, timeout=10)
    expect((failed.returncode, denied.exists()), (2, False))
    expect(b"recursive call cycle" in failed.stderr, True)
    for source in [
        b"",
        b"fn main2()->unit{}",
        b"fn main()->u64{0}",
        b"fn main()->unit needs{stdout}{print(1) print(2)}",
        b"fn main()->unit needs{stdout}{println(1)}",
        b"fn main()->unit needs{stdout}{write(-9223372036854775809)}",
        b"fn f(x:i64)->i64{x+1}fn main()->unit{}",
        b"fn main()->unit needs{stdout}{print(18446744073709551616)}",
        b'fn main()->unit needs{stdout}{print("',
        b'fn main()->unit needs{stdout}{print("\\x00")}',
        b'fn main()->unit needs{stdout}{print("\0")}',
        b'fn main()->unit{yield_cpu()}',
        b'fn main()->unit{let n=packed_remove(0,1,512);}',
        b'fn main()->unit needs{native}{let n=packed_read(0,2);}',
        b'fn main()->unit needs{native}{let n=packed_write(0,2);}',
        b'fn main()->unit needs{native}{let n=write_cells(0,2);}',
        b'fn main()->unit needs{stdout}{let n=write_cells(0,2);}',
        b'fn main()->unit needs{native}{let n=read_cells(0,8);}',
        b'fn main()->unit needs{stdin}{let n=read_cells(0,8);}',
        b'fn main()->unit needs{native}{let r=capture_begin(0,1);}',
        b'fn main()->unit needs{stdout}{let r=capture_begin(0,1);}',
        b'fn main()->unit needs{native}{let r=capture_end();}',
        b'fn main()->unit needs{stdout}{let r=capture_end();}',
        b'fn main()->unit needs{native,stdout}{let r=capture_begin(0,true);}',
        b'fn main()->unit needs{native,fs}{let r=stdin_save();}',
        b'fn main()->unit needs{native,stdin}{let r=stdin_restore();}',
        b'fn main()->unit needs{fs,stdin}{let r=stdin_seek(0,1);}',
        b'fn main()->unit needs{native,fs,stdin}{let r=stdin_seek(false,1);}',
        b'fn main()->unit needs{native}{let r=redirect_input("file");}',
        b'fn main()->unit needs{fs}{let r=redirect_input("file");}',
        b'fn main()->unit needs{native,fs}{let r=redirect_input(0);}',
        b'fn main()->unit needs{native}{let r=redirect("file",1);}',
        b'fn main()->unit needs{fs}{let r=file_read("file",0,1);}',
        b'fn main()->unit needs{native}{let r=file_write_new("file",0,1);}',
        b'fn main()->unit needs{native,fs}{let r=file_info("file",0,1);}',
        b'fn main()->unit needs{native}{let r=packed_file_info_at(0,0,false);}',
        b'fn main()->unit needs{fs}{let r=packed_file_info_at(0,0,true);}',
        b'fn main()->unit needs{native,fs}{let r=packed_file_info_at(0,0,1);}',
        b'fn main()->unit{let x=bytes_remaining();}',
        b'fn main()->unit{let x=packed_slice(33554432,1);}',
        b'fn main()->unit{let x=packed_slice(18446744073709551615,0);}',
        b'fn main()->unit{let x:slice=0;}',
        b'fn main()->unit{let x=subslice(0,0,0);}',
        b'fn main()->unit{let x=slice_get(packed_slice(0,1),0);}',
        b'fn main()->unit{let x=slice_put(packed_slice(0,1),0,1);}',
        b'fn main()->unit{let x=bytes_to_cells("",0,1);}',
        b'fn main()->unit needs{native}{let x=bytes_to_cells(1,0,1);}',
        b'fn main()->unit{let x=bytes_from_cells(0,1);}',
        b'fn main()->unit{let v=fault("missing",0);}',
        b'fn main()->unit needs{stderr}{let v=fault_status("missing",0,1);}',
        b'fn main()->unit needs{native,stdout}{let r=write_error("no");}',
        b'fn main()->unit needs{stderr}{let r=write_error(5);}',
        b'fn main()->unit needs{native}{let v=fault_status("missing",0,true);}',
        b'fn main()->unit{let x=cell(0);}',
        b'fn main()->unit{let x=put_cell(0,1);}',
        b'fn main()->unit{let x=pixel_load(0);}',
        b'fn main()->unit{let x=pixel_store(0,1);}',
        b'fn main()->unit needs{native}{let x=pixel_store(0,true);}',
        b'fn main()->unit{write("no")}',
        b'fn main()->unit needs{stdin}{let b=read_byte();}',
        b'fn main()->unit needs{native}{let b=read_byte();}',
        b'fn main()->unit needs{stdout}{print(true)}',
        b'fn main()->unit needs{stdout}{let x=emit_byte(0);}',
        b'fn main()->unit{let bad=arg(1);}',
        b'fn main()->unit{let bad=argc();}',
        b'fn main()->unit needs{args}{let bad=env("OIL_TEST_A");}',
        b'fn main()->unit needs{args}{let bad=has_env("OIL_TEST_A");}',
        b'fn main()->unit needs{env}{let bad=env(9);}',
        b'fn main()->unit needs{env}{let bad=has_env(true);}',
        b'fn main()->unit needs{args}{let bad=arg(true);}',
        b'fn main()->unit{let bad=len(5);}',
        b'fn main()->unit{let bad="\\z";}',
        b'fn main()->unit{let bad="unterminated;}',
        b"fn main()->unit{let i:u64=true;}",
        b"fn main()->unit{process_exit(1)}",
        b"fn main()->unit{let x=9/0;}",
        b"fn main()->unit{let x=18446744073709551615+1;}",
        b"fn main()->unit{let x=3-4;}",
        b"fn main()->unit{let x=2;let x=3;}",
    ]:
        src.write_bytes(source)
        denied = tmp / "invalid"
        reference = subprocess.run([*seed, "check", src], capture_output=True, timeout=10)
        actual = subprocess.run([*command, src, "-o", denied], capture_output=True, timeout=10)
        expect((reference.returncode, actual.returncode, denied.exists()), (2, 2, False))
        expect(actual.stderr, reference.stderr)
    denied.write_bytes(b"untouched")
    r = subprocess.run([*command, "hello.oil", "-o", denied], capture_output=True, timeout=10)
    expect((r.returncode, denied.read_bytes()), (2, b"untouched"))
    denied.unlink()
    if shutil.which("llvm-objdump"):
        first = tmp / f"target-{arch}-0"
        listing = subprocess.check_output(
            ["llvm-objdump", "--macho", "--exports-trie", "-d", first], text=True
        )
        for symbol in ("_main", "__mh_execute_header", "svc", "ret"):
            if symbol not in listing:
                raise AssertionError(f"missing {symbol} in llvm-objdump")
    bundle.save()
    print(f"Verified signatures, {len(cases) + 9} compiled Darwin programs and checker errors from linux-{arch}")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), sys.argv[2], sys.argv[3:])
