"""Exercise exclusive file reads, descriptor lifetime and stdin on Linux."""
import os
import platform
import resource
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def cap_descriptors():
    # Fewer descriptors than the number of opens in each test loop.
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))


def source_boundaries(compiler, folder, host):
    # The same literal and final comment cross several input pages.
    a = b'fn text()->bytes{"' + b"x" * 8150 + b'"} // no newline'
    b = b'fn main()->unit needs{stdout}{print(len(text()))}'
    one, two, output = (folder / (host + name) for name in ("a.oil", "b.oil", ".elf"))
    one.write_bytes(a)
    two.write_bytes(b)
    subprocess.run([*compiler, "build", one, two, "-o", output], check=True, timeout=10)
    source = a + b"\n" + b
    assert subprocess.check_output(compiler, input=source, timeout=10) == output.read_bytes()
    for cut in (0, 4095, 4096, 4097, 8191, 8192, len(source)):
        r = subprocess.run(compiler, input=source[:cut] + b"\0" + source[cut:],
                           capture_output=True, timeout=10)
        assert r.returncode == 2 and r.stdout == b"", r
        assert r.stderr == f"invalid or oversized source {cut}\n".encode(), r


def copy_input(compiler, runner, folder, host):
    source = folder/"copy.oil"
    exe = folder/f"copy-{host}"
    source.write_text("""
fn report(r:result)->unit needs{stdout}{
    match r {ok(n){print(n)}err(code){write("E"); print(code)}}
}
fn main()->unit needs{native,args,stdout}{
    let last=put_cell(4194303,300);
    report(bytes_to_cells("ab",4194303,1));
    print(cell(4194303));
    report(bytes_to_cells("a",4194303,2));
    report(bytes_to_cells("",4194304,0));
    report(bytes_to_cells("a",4194304,0));
    report(bytes_to_cells("",18446744073709551615,0));
    report(bytes_to_cells("",1,18446744073709551615));
    let text=arg(0);
    let n=len(text);
    let first=wrap_sub(4194304,n);
    report(bytes_to_cells(text,first,n));
    let saved=bytes_from_cells(first,n);
    report(bytes_to_cells(saved,7,65536));
    write(bytes_from_cells(7,n))
}""")
    subprocess.run([*compiler, "build", source, "-o", exe], check=True, timeout=10)
    for text in (b"", b"x", b"\xff\x80", b"12345678"*8192):
        size = str(len(text)).encode() + b"\n"
        got = subprocess.check_output([*runner, exe, text], timeout=5)
        assert got == b"E27\n300\nE22\n0\nE27\nE22\nE22\n" + size*2 + text


def create_files(command, folder):
    folder.mkdir()
    full, empty, link, dangling, missing = (folder / n for n in
                                           ("full", "empty", "link", "dangling", "absent"))
    link.symlink_to(full)
    dangling.symlink_to(missing)
    outputs = [folder / f"part-{n}" for n in range(40)]

    def setup():
        cap_descriptors()
        os.umask(0o027)

    r = subprocess.run([*command, "save", full, empty, link, dangling, *outputs],
                       input=b"A\0", capture_output=True, preexec_fn=setup, timeout=30)
    assert (r.returncode, r.stdout, r.stderr) == (0, b"begin\nend\n", b""), r
    data = bytes(range(256)) * 16384
    assert full.read_bytes() == data and empty.read_bytes() == b""
    assert all(p.read_bytes() == data[-4097:] for p in outputs)
    assert link.is_symlink() and dangling.is_symlink() and not missing.exists()
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in (full, empty, *outputs))


def environment(compiler, folder, host, runner, images):
    # Include equal signs in a value and a prefix key before its shorter peer.
    values = {b"OIL_TEST_AB": b"first", b"OIL_TEST_EMPTY": b"",
              b"OIL_TEST_A": b"a=b=c", b"Oil_Mixed": b"Case", b"OIL_TEST_RAW": b"\xff"}
    for target in ("x64", "arm64"):
        exe = folder / f"env-{host}-{target}"
        subprocess.run([*compiler, "build", HERE / "environment.oil", "-o", exe,
                        "--target", f"linux-{target}"], check=True, timeout=15)
        assert images.setdefault(("env", target), exe.read_bytes()) == exe.read_bytes()
        if host == target:
            for args in [[], [b"OIL_TEST_AB", b"Oil_Mixed", b"oil_mixed", b"OIL_TEST",
                               b"OIL_TEST_RAW", b"OIL_TEST_A=a", b"=", b"x" * 1024]]:
                keys = args + [b"OIL_TEST_A", b"OIL_TEST_EMPTY", b"", b"OIL_TEST_A="]
                expected = b"".join(b"present=" + values[k] + b"\n" if k in values
                                    else b"absent=\n" for k in keys)
                # Keep the emulator loader path when it is dynamically linked.
                env = dict(values)
                if "LD_LIBRARY_PATH" in os.environ:
                    env[b"LD_LIBRARY_PATH"] = os.fsencode(os.environ["LD_LIBRARY_PATH"])
                assert subprocess.check_output([*runner, exe, *args], env=env, timeout=10) == expected


def verify_files(folder, command):
    folder.mkdir()
    empty, data, full, absent = [folder / n for n in ("empty", "a file", "full", "absent")]
    empty.touch()
    data.write_bytes(bytes(range(256)) * 4096)
    full.write_bytes(bytes(range(256)) * 16384)
    create_files(command, folder / "save")
    with (folder / "write-only").open("wb") as handle:
        subprocess.run([*command, "unreadable"], stdin=handle, check=True, timeout=10)
    for argument, status, message in [
        ("syntax", 3, b"syntax error 18446744073709551615\n"),
        ("runtime", 5, b"runtime error 0\n"),
    ]:
        r = subprocess.run([*command, argument], capture_output=True, timeout=5)
        assert (r.returncode, r.stdout, r.stderr) == (status, b"", message), r
    for args, status, output in [
        ([empty, data, absent], 0, b"\0\xffBdone\n"),
        (["exit"], 1, b""),
        (["diff"], 2, b""),
        (["full", full], 0, b""),
        (["seek", data], 0, b""),
    ]:
        r = subprocess.run([*command, *args], input=b"A\0\xffB",
                           preexec_fn=cap_descriptors, capture_output=True, timeout=20)
        assert (r.returncode, r.stdout, r.stderr) == (status, output, b""), r


def verify():
    arch = {"aarch64": "arm64", "x86_64": "x64"}[platform.machine()]
    targets = {arch: []}
    if arch == "x64" and os.environ.get("QEMU_AARCH64"):
        targets["arm64"] = [os.environ["QEMU_AARCH64"]]
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        images = {}
        for host, runner in targets.items():
            compiler = [*runner, ROOT / "seeds" / f"oil-linux-{host}"]
            source_boundaries(compiler, folder, host)
            copy_input(compiler, runner, folder, host)
            environment(compiler, folder, host, runner, images)
            bad = folder / "bad.oil"
            for effects, body, diagnostic in [
                ("stdout", 'bytes_to_cells("x",0,1)', "missing effect"),
                ("native", 'bytes_to_cells(0,0,1)', "invalid arguments"),
                ("args", 'env("OIL_TEST_A")', "missing effect"),
                ("native", 'has_env("OIL_TEST_A")', "missing effect"),
                ("env", 'env(123)', "invalid arguments"),
                ("env,env", 'has_env("")', "duplicate effect"),
                ("native", 'file_write_new("x",0,1)', "missing effect"),
                ("fs", 'file_write_new("x",0,1)', "missing effect"),
                ("fs,native", 'file_write_new("x",false,1)', "invalid arguments"),
                ("native", 'file_read("file",0,1)', "missing effect"),
                ("fs", 'file_read("file",0,1)', "missing effect"),
                ("fs", 'redirect_input("file")', "missing effect"),
                ("native", 'redirect_input("file")', "missing effect"),
                ("native,fs", "stdin_save()", "missing effect"),
                ("native,stdin", "stdin_restore()", "missing effect"),
                ("fs,stdin", "stdin_save()", "missing effect"),
                ("native,stdin", "stdin_seek(0,0)", "missing effect"),
                ("native,fs", "stdin_seek(0,1)", "missing effect"),
                ("fs,stdin", "stdin_seek(0,2)", "missing effect"),
                ("native,fs,stdin", "stdin_seek(false,0)", "invalid arguments"),
                ("native", "read_cells(0,1)", "missing effect"),
                ("stdin", "read_cells(0,1)", "missing effect"),
                ("stdout", "process_exit(1)", "missing effect"),
                ("stdout", 'fault_status("error",2,3)', "missing effect"),
                ("native", 'fault_status("error",2,false)', "invalid arguments"),
                ("native", "process_exit(true)", "invalid arguments"),
                ("native,fs", 'file_read(1,0,1)', "invalid arguments"),
                ("native,stdin", 'read_cells(0,false)', "invalid arguments"),
            ]:
                bad.write_text(f"fn main()->unit needs{{{effects}}}{{let x={body};}}")
                check = subprocess.run([*compiler, "check", bad], capture_output=True, timeout=10)
                assert check.returncode == 2 and diagnostic.encode() in check.stderr, check
            for target in ("x64", "arm64"):
                exe = folder / f"{host}-{target}"
                subprocess.run([*compiler, "build", HERE / "file.oil", "-o", exe,
                                "--target", f"linux-{target}"], check=True, timeout=15)
                assert images.setdefault(target, exe.read_bytes()) == exe.read_bytes()
                if host != target:
                    continue
                verify_files(folder / target, [*runner, exe])
                print(f"Verified file, stdin, exit, effects and descriptor bounds on linux-{target}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--native-file":
        with tempfile.TemporaryDirectory() as tmp:
            verify_files(Path(tmp) / "native", [Path(sys.argv[2]).resolve()])
        print("Verified independent file I/O, descriptor limits and stdin on the native host")
    elif len(sys.argv) == 1:
        verify()
    else:
        sys.exit("Usage: verify.py [--native-file EXECUTABLE]")
