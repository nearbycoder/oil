"""Compare freestanding directory and metadata calls against local kernel results."""
import json
import os
import platform
import resource
import stat
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def limit():
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))


def probe(runner, folder):
    def invoke(*args, data=b"", stderr=b""):
        r = subprocess.run([*runner, *args], input=data, capture_output=True,
                           timeout=15, preexec_fn=limit)
        assert (r.returncode, r.stderr) == (0, stderr), (args, r)
        return r.stdout

    data, empty, small = (folder / name for name in ("data", "empty", "small"))
    assert invoke("pin", data, small / "a", folder / "listener",
                  "", ".", "..", "/tmp", "../item", "nested/path") == b""
    assert invoke("scan", small, small / "a", folder / "missing", empty) == b""
    for name in ("link", "hard", "fifo", "directory", "..test", "...", "λ", "x"*255, "\udcff"):
        for flag in ("follow", "self"):
            assert invoke("child", data, name, flag, data / name) == b""
    assert invoke("bounds", small, empty, folder / "missing", small / "a",
                  data=b"B", stderr="test λ\n".encode()) == b"ok\n"
    for name in ("link", "missing-link"):
        link = data / name
        assert invoke("paths", link, folder / "missing") == os.getcwdb() + b"\0" + os.readlink(bytes(link))
    assert invoke("list", empty) == b""
    entries = invoke("list", data)
    assert invoke("bulk", data) == entries
    assert invoke("bulk", empty) == b""
    lengths = folder / "lengths"
    assert invoke("bulk", lengths) == invoke("list", lengths)
    for width in range(1, 34):
        folder_for_width = folder / f"width-{width}"
        assert invoke("bulk", folder_for_width)[1:] == b"X" * width + b"\0"
    assert invoke("checks", small) == b""
    start = time.time_ns() // 1000000
    clock = int(invoke("time"))
    assert start <= clock <= time.time_ns() // 1000000
    found = {}
    while entries:
        dtype = entries[0]
        name, entries = entries[1:].split(b"\0", 1)
        assert name and name not in found, name
        found[name] = dtype
    assert found.keys() == set(os.listdir(bytes(data)))
    for name, dtype in found.items():
        mode = os.lstat(bytes(data) + b"/" + name).st_mode
        assert dtype in (0, stat.S_IFMT(mode) >> 12), (name, dtype)
    for item in ("link", "hard", ".", "sparse", "fifo", ".hidden", "..test", "λ"):
        path = data / item
        for follow in (False, True):
            assert invoke("meta", path, "follow" if follow else "self") == b""
            actual = list(map(int, invoke("info", path, "follow" if follow else "self").split()))
            s = os.stat(path, follow_symlinks=follow)
            dev = (os.major(s.st_dev) << 32) | os.minor(s.st_dev)
            fields = [s.st_mode, s.st_size, s.st_blocks, dev, s.st_ino,
                      s.st_nlink, s.st_uid, s.st_gid]
            for stamp in (s.st_mtime_ns, s.st_atime_ns, s.st_ctime_ns):
                sec, nsec = divmod(stamp, 10**9)
                fields.extend([sec % (1 << 64), nsec])
            fields.append(s.st_blksize)
            assert fields == actual[:15], (item, follow, fields, actual)
            assert len(actual) == 16 and actual[15] & 0x7ff == 0x7ff


def main():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    if host == "x64" and os.environ.get("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"]]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        data = folder / "data"
        for root in (data, folder / "empty", folder / "small"):
            root.mkdir()
        (folder / "small/a").touch()
        (folder / "lengths").mkdir()
        for width in range(1, 256):
            (folder / "lengths" / ("x" * width)).touch()
            if width <= 33:
                single = folder / f"width-{width}"
                single.mkdir()
                (single / ("X" * width)).touch()
        for i in range(2400):
            (data / f"entry-{i:04d}").touch()
        for name in (".hidden", "..test", "...", "x" * 255, "λ", "an\nentry", "\udcff"):
            (data / name).touch()
        with (data / "sparse").open("wb") as out:
            out.truncate(2**33 + 47)
        os.link(data / "sparse", data / "hard")
        os.symlink("hard", data / "link")
        os.symlink(b"../broken/\xff" + b"p" * 513, data / "missing-link")
        os.mkfifo(data / "fifo")
        (data / "directory").mkdir()
        images = {}
        for arch, runner in runners.items():
            compiler = [*runner, ROOT / "seeds" / f"oil-linux-{arch}"]
            for effect, call in [
                ("stdout", 'write_error("diagnostic")'),
                ("native", 'dir_read(".",0,100)'),
                ("fs", 'dir_read(".",0,100)'),
                ("native", 'cwd(0,1)'),
                ("fs", 'cwd(0,1)'),
                ("native", 'read_link(".",0,1)'),
                ("fs", 'read_link(".",0,1)'),
                ("native", 'file_info_at(0,0,true)'),
                ("native", 'packed_dir_read(".",0,16)'),
                ("fs", 'dir_read_at(0,0,16)'),
                ("native", "packed_dir_read_at(0,0,16)"),
                ("fs", "packed_file_info_at(0,0,false)"),
                ("native", "packed_file_info_at(0,0,true)"),
                ("fs", "packed_file_info_in(0,0,false)"),
                ("native", "packed_file_info_in(0,0,true)"),
                ("fs", "packed_usage_in(0,0,false)"),
                ("native", "packed_usage_in(0,0,true)"),
                ("fs", "packed_dir_select(0)"),
                ("native", "packed_dir_select(0)"),
                ("fs", "packed_dir_scan(0,0,4096)"),
                ("native", "packed_dir_scan(0,0,4096)"),
                ("native", "dir_release()"),
                ("native", 'unix_ms()'),
                ("native", 'file_info(".",0,true)'),
                ("fs", 'file_info(".",0,true)'),
            ]:
                bad = folder / "invalid.oil"
                bad.write_text(f"fn main()->unit needs{{{effect}}}{{let x={call};}}")
                result = subprocess.run([*compiler, "check", "--json", bad],
                                        capture_output=True, timeout=5)
                assert result.returncode == 2, result
                assert json.loads(result.stdout)["diagnostics"][0]["code"] == "effect"
            for target in ("x64", "arm64"):
                exe = folder / f"probe-{arch}-{target}"
                subprocess.run([*compiler, "build", HERE / "probe.oil", "-o", exe,
                                "--target", f"linux-{target}"], check=True, timeout=15)
                assert images.setdefault(target, exe.read_bytes()) == exe.read_bytes()
                if arch == target:
                    probe([*runner, exe], folder)
            print(f"Verified directory batches, stat fields, stderr and descriptor bounds on linux-{arch}")


if __name__ == "__main__":
    main()
