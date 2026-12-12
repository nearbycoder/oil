"""Compile both Linux targets. All runtime traffic uses private Unix sockets."""
import json
import os
import platform
import resource
import select
import socket
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
SOURCES = ["../deadline/deadline.oil", "../deadline/clock.oil", "../tasks/tasks.oil",
           "../reactor/timers.oil", "../reactor/reader.oil", "../reactor/writer.oil",
           "io.oil", "session.oil"]
MAX_WORD = 2**64 - 1
LIMIT = 2**21
CAN = b"\x18"


def contracts(compiler, folder):
    bad = folder / "bad.oil"
    valid = "fn session_handle(f:SessionFrame)->result<u64,SessionRejection>{ok(f.size)}"
    for missing in ("clock", "native", "local"):
        effects = ", ".join(e for e in ("clock", "native", "local") if e != missing)
        body = f'fn main()->unit needs{{{effects}}}{{let r=session_once("s",0,1,Deadline(0,1,false));}}'
        reject(compiler, bad, valid + "\n" + body, "missing effect", bad)
    reject(compiler, bad, "fn session_handle(f:SessionFrame)->result{ok(f.size)}\nfn main()->unit{}",
           "try error type mismatch", "session.oil")
    effectful = valid.replace("{ok(f.size)}", " needs{local}{let h=local_close(1);ok(f.size)}")
    reject(compiler, bad, effectful + "\nfn main()->unit{}", "missing effect", "session.oil")


def reject(compiler, bad, source, message, where):
    bad.write_text(source)
    run = subprocess.run([*compiler, "check", "--strict-borrows", "--json", *SOURCES, bad],
                         cwd=HERE, capture_output=True, timeout=20)
    assert run.returncode == 2, run
    diag, = json.loads(run.stdout)["diagnostics"]
    assert diag["message"] == message and diag["file"] == str(where), diag


def instrument(folder):
    # Only the third test image uses these local copies. Count every close/join
    # and force short writes plus EINTR/EAGAIN on the same real descriptors.
    edits = {
        "session.oil": {"local_listen(": "probe_listen(", "local_close(": "probe_close(",
                        "task_join(": "probe_join("},
        "io.oil": {"local_try_accept(": "probe_accept("},
        "../reactor/writer.oil": {"local_write(": "probe_write("},
        "tests/server.oil": {"session_once(path, BASE, limit, stop)": "probe_once(path, limit, stop, mode)"},
    }
    files = []
    for name in [*SOURCES, "tests/server.oil"]:
        if name not in edits:
            files.append(name)
            continue
        source = (HERE / name).read_text()
        for old, new in edits[name].items():
            assert old in source, (name, old)
            source = source.replace(old, new)
        path = folder / Path(name).name
        path.write_text(source)
        files.append(path)
    return [*files, "tests/probe.oil"]


def images(folder, runners):
    binaries = {}
    programs = {"example": [*SOURCES, "example.oil"], "server": [*SOURCES, "tests/server.oil"],
                "probe": instrument(folder)}
    for arch, runner in runners.items():
        compiler = [*runner, f"../../seeds/oil-linux-{arch}"]
        contracts(compiler, folder)
        for target in ("x64", "arm64"):
            for name, sources in programs.items():
                binary = folder / f"{name}-{arch}-{target}"
                subprocess.run([*compiler, "build", "--strict-borrows", *sources, "-o", binary,
                                "--target", f"linux-{target}"], cwd=HERE, check=True, timeout=30)
                original = binaries.setdefault((name, target), binary)
                assert original.read_bytes() == binary.read_bytes(), (name, target)
    return binaries


def frame(payload):
    return len(payload).to_bytes(4, "big") + payload


def read_all(peer):
    with peer.makefile("rb") as f:
        return f.read()


def line(proc):
    assert select.select([proc.stdout], [], [], 7)[0], "server did not finish a turn"
    data = proc.stdout.readline()
    assert data, (proc.poll(), proc.stderr.read())
    return data.decode("ascii").strip()


def restrict_fds():
    resource.setrlimit(resource.RLIMIT_NOFILE, (24, 24))


@contextmanager
def server(command, *args):
    proc = subprocess.Popen([*command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, preexec_fn=restrict_fds)
    try:
        yield proc
        out, err = proc.communicate(timeout=5)
        assert (proc.returncode, out, err) == (0, b"", b""), (proc.returncode, out, err)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.communicate()


@contextmanager
def connect(path):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(7)
        end = time.monotonic() + 3
        while True:
            try:
                peer.connect(str(path))
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if time.monotonic() >= end:
                    raise
                time.sleep(0.001)
        mode = path.lstat().st_mode
        assert stat.S_ISSOCK(mode) and stat.S_IMODE(mode) == 0o600
        yield peer


def example(command, folder):
    path = folder / "example.sock"
    with server(command, path) as proc:
        with connect(path) as peer:
            peer.sendall(frame(b"a\0z!"))
            assert read_all(peer) == frame(b"A\0Z!")
        assert line(proc) == "4"
    assert not path.exists()


def failure(kind, code, detail=0, sent=0, peer=0, listener=0):
    return f"err {kind} {code} {detail} {sent} 0 {peer} {listener}"


def sessions(command, folder, probe):
    path = folder / ("s" * (106 - len(os.fsencode(folder))))
    occupied = folder / "occupied"
    occupied.write_bytes(b"keep")
    with server(command, path, occupied) as proc:
        assert line(proc) == "ready"
        assert not path.exists() and occupied.read_bytes() == b"keep"
        baseline = set(os.listdir(f"/proc/{proc.pid}/fd"))

        def begin(mode=b"r"):
            assert not path.exists()
            proc.stdin.write(mode)
            proc.stdin.flush()
            return connect(path)

        def finish(expected=None, replaced=False):
            result = line(proc)
            assert expected is None or result == expected, (result, expected)
            assert path.exists() == replaced
            assert set(os.listdir(f"/proc/{proc.pid}/fd")) == baseline
            return result

        def exchange(payload, expected=None, reply=None, mode=b"r"):
            wire = frame(payload)
            with begin(mode) as peer:
                peer.sendall(wire)
                assert read_all(peer) == (b"" if expected else frame(reply if reply is not None else payload))
            size = len(payload) if reply is None else len(reply)
            finish(expected or f"ok {len(payload)} {size}")

        exchange(b"", mode=b"z")
        with begin(b"z") as peer:
            peer.sendall((1).to_bytes(4, "big"))
            assert read_all(peer) == b""
        finish(failure(1, 90))
        exchange(b"")
        exchange(b"\x04\0", reply=b"\x04\0\xff")
        exchange(b"\x03", failure(2, 90, 2))
        exchange(b"\x01", failure(2, 110, MAX_WORD))
        exchange(b"\x02", failure(2, MAX_WORD, 125))
        # One process, slot, workspace and path. More turns than the runtime
        # stream table or the child's fd limit could support with leaks.
        for i in range(48):
            if i % 3 == 1:
                exchange(b"\x01", failure(2, 110, MAX_WORD))
            elif i % 3 == 2:
                with begin() as peer:
                    # This command would raise a typed error if dispatched.
                    peer.sendall(frame(b"\x01") + CAN)
                    assert read_all(peer) == b""
                finish(failure(3, 125))
            else:
                exchange(b"echo\0" + bytes(range(256)) * (i + 1))

        # Replacement is a second, live listener at the same name. Its
        # connections must still work after either a success or a rejection.
        for rejected in (False, True):
            mode = b"f" if probe else b"r"
            with begin(mode) as peer, socket.socket(socket.AF_UNIX) as other:
                path.unlink()
                other.bind(str(path))
                other.listen()
                other.settimeout(3)
                peer.sendall(frame(b"\x01" if rejected else b"hello"))
                assert read_all(peer) == (b"" if rejected else frame(b"hello"))
                close_error = 5 if probe else 0
                expected = (failure(2, 110, MAX_WORD, peer=close_error, listener=116) if rejected else
                            failure(5, close_error or 116, sent=9, peer=close_error, listener=116))
                finish(expected, replaced=True)
                with socket.socket(socket.AF_UNIX) as client:
                    client.connect(str(path))
                    with other.accept()[0] as accepted:
                        accepted.sendall(b"!")
                        assert client.recv(1) == b"!"
                path.unlink()

        begin(b"a")  # No peer, only a listener to release.
        finish(failure(4, 110))
        for wire, expected in [(b"", failure(3, 125)), (b"\0\0", failure(1, 74)),
                               (frame(b"short")[:-1], failure(1, 74)),
                               ((LIMIT + 1).to_bytes(4, "big"), failure(1, 90)),
                               (frame(b"x") + b"!", failure(1, 74))]:
            with begin() as peer:
                peer.sendall(wire)
                peer.shutdown(socket.SHUT_WR)
                assert read_all(peer) == b""
            finish(expected)

        # Trickle across the original cutoff, then cancel at a deadline tie.
        for mode, expected in [(b"d", failure(4, 110)), (b"c", failure(3, 125))]:
            with begin(mode) as peer:
                peer.sendall((64).to_bytes(4, "big"))
                for _ in range(40):
                    if select.select([peer], [], [], 0.04)[0]:
                        break
                    try:
                        peer.sendall(b"x")
                    except BrokenPipeError:
                        break
                else:
                    raise AssertionError("partial reads extended the deadline")
                assert read_all(peer) == b""
            finish(expected)

        large = frame(bytes(range(256)) * (LIMIT // 256))
        with begin() as peer:
            peer.sendall(large[:1])
            time.sleep(0.01)
            peer.sendall(large[1:])
            peer.shutdown(socket.SHUT_WR)
            assert peer.recv(1, socket.MSG_PEEK)
            time.sleep(0.02)
            assert read_all(peer) == large
        finish(f"ok {LIMIT} {LIMIT}")

        # Hold all output until the server reports its result. Actual bytes
        # must match exactly the reported wire prefix, including the header.
        for mode, kind, reason in [(b"d", 4, 110), (b"r", 3, 125)]:
            with begin(mode) as peer:
                peer.sendall(large)
                assert peer.recv(1, socket.MSG_PEEK)
                if mode == b"r":
                    peer.sendall(CAN)
                outcome = finish()
                prefix = read_all(peer)
                assert 0 < len(prefix) < len(large) and large.startswith(prefix)
                assert outcome == failure(kind, reason, sent=len(prefix)), (outcome, len(prefix))
        # Disconnect with a reply outstanding. Linux may surface the close
        # on either the control read or the next send.
        with begin() as peer:
            peer.sendall(large)
            assert peer.recv(1, socket.MSG_PEEK)
        status, kind, code, detail, sent, *cleanup = finish().split()
        assert (status, kind, detail, cleanup) == ("err", "3", "0", ["0"] * 3)
        assert int(code) in (32, 104) and 0 < int(sent) < len(large)
        exchange(b"last")
        with begin(b"x") as peer:
            assert read_all(peer) == b""
        finish(failure(1, 75))


def verify():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    guest, key = ("arm64", "QEMU_AARCH64") if host == "x64" else ("x64", "QEMU_X86_64")
    runners = {host: []}
    if os.getenv(key):
        runners[guest] = [os.environ[key]]
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        folder = Path(tmp)
        binaries = images(folder, runners)
        for arch, run in runners.items():
            example([*run, binaries["example", arch]], folder)
            for name in ("server", "probe"):
                sessions([*run, binaries[name, arch]], folder, name == "probe")
            print(f"Verified session cleanup, cancellation, deadlines and short writes on linux-{arch}")
    if guest in runners:
        print("Both seeds produced byte-identical images for both Linux targets.")
    else:
        print(f"Built linux-{guest}. Set {key} to run it and compare both seeds.")


if __name__ == "__main__":
    verify()
