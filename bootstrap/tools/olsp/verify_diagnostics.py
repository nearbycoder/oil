"""Exercise the optional listener, launcher, and versioned LSP notifications."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys
import tempfile

from verify import changed, closed, finish, init, mib, opened, parse, point, query, rpc, uri

folder, host, emulator, other = sys.argv[1:]
targets = [(host, [])] + ([(other, [emulator])] if emulator else [])
valid = "fn main()->unit{}"
edit = "fn f(x:u64)->u64{x/2}fn main()->unit{let n=f(7);}"
failure = edit.replace("/2", "/0")
unknown = 'fn main()->unit{\r\nlet s="α🌱"; missing()}'
label = "<editor>"


@contextmanager
def listener(command, status=0):
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        path = os.path.join(tmp, "stream")
        with subprocess.Popen([*command, "--stats", label, path], stdin=subprocess.DEVNULL,
                              stdout=-1, stderr=-1) as p:
            try:
                assert select.select([p.stdout], [], [], 5)[0]
                assert p.stdout.readline() == b"ready\n"
                yield path
                out, err = p.communicate(timeout=5)
                assert (p.returncode, out, err) == (status, b"", b""), (p.returncode, out, err)
                assert not os.path.exists(path)
            finally:
                if p.poll() is None:
                    p.kill()


def packet(text):
    data = text.encode()
    return struct.pack("<I", len(data)) + data


def stream(checker, regular):
    # Force both body reuse and a speculative failure followed by a full
    # retry. The exact statistics and error locations must match stdio.
    signed_local = "fn f()->bool{let x:i64=-4;x/2<0}fn main()->unit{let x=f();}"
    signed_param = "fn f(n:i64[-2..=3])->bool{n<1}fn main()->unit{let x=f(-2);}"
    # The two user names collide with len's bucket. The success reset must
    # keep the builtin while dropping the now-absent forward declaration.
    chain = 'fn f1035()->u64{f3576()}fn f3576()->u64{len("ab")}fn main()->unit{let n=f1035();}'
    cases = [edit, edit.replace("/2", "/3"), edit.replace("/2", "/3"), failure,
             signed_local, signed_local, signed_local.replace("/2", "/3"),
             signed_local.replace("/2", "/0"), signed_param, signed_param,
             signed_param.replace("f(-2)", "f(-3)"), signed_param,
             chain, chain, chain[chain.index("fn f3576"):], 'fn main()->unit{let n=len("ab");}',
             unknown, "", "fn", "use dep;" + valid, "model Demo{}", valid,
             "fn main()->unit{\0}", valid.ljust(65536), valid]
    messages = [packet(text) for text in cases]
    expected = subprocess.check_output([*regular, "--stats", label], input=b"".join(messages),
                                       timeout=15).splitlines(keepends=True)
    assert [json.loads(row).get("reused") for row in expected[:16]] == [
        0, 1, 2, None, 0, 2, 1, None, 0, 0, None, 0, 0, 3, None, 0]
    with listener(checker) as path, socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(path)
        with sock.makefile("rb") as reply:
            for i, message in enumerate(messages):
                for chunk in (message[:1], message[1:3], message[3:7], message[7:]):
                    sock.sendall(chunk)
                assert reply.readline() == expected[i], (i, cases[i][:80])
    for bad in [b"\x01", packet(valid)[:-1], struct.pack("<I", 65537)]:
        with listener(checker, 2) as path, socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(path)
            sock.sendall(bad)
            sock.shutdown(socket.SHUT_WR)
            assert sock.recv(1) == b""


def traffic():
    alt = "untitled:other"
    return (init + changed(unknown, 1) + opened(unknown, version=-3)
            + changed(valid, -3) + changed(valid, -4)
            + changed([{"text": valid}, {"range": {}, "text": "bad"}], -2)
            + query(1) + opened(valid, alt) + changed(edit, -2)
            + changed(failure, 0) + changed("fn main(", 1) + query(2)
            + changed([{"text": "bad"}, {"text": valid}], 2)
            + changed(valid.ljust(65536), 3) + changed(valid.ljust(65537), 4)
            + query(3) + changed(" " * (2 * mib + 1), 5) + changed(valid, 4) + query(4)
            + changed(valid, 6) + closed() + closed()
            + rpc("textDocument/didOpen", params={"textDocument": {"uri": uri, "text": ""}})
            + closed(alt) + finish)


def verify_wire(wire):
    rows = parse(wire, diagnostics=True)
    replies = [row for row in rows if "id" in row]
    assert [r["id"] for r in replies] == [0, 1, 2, 3, 4, 99]
    assert [r["result"] and r["result"][0]["name"] for r in replies[1:-1]] == [
        "main", None, "main", None]
    notes = [row["params"] for row in rows if "method" in row]
    assert [m.get("version") for m in notes] == [-3, 1, -2, 0, 1, 2, 3, 4, 5, 6, None, None, None]
    assert [i for i, m in enumerate(notes) if m["uri"] != uri] == [1, 12]
    assert all(len(m["diagnostics"]) <= 1 for m in notes)
    issues = {i: m["diagnostics"][0] for i, m in enumerate(notes) if m["diagnostics"]}
    assert set(issues) == {0, 3, 4, 7, 8, 11}, issues
    assert all(issue["source"] == "ocheck" for issue in issues.values())
    assert [i for i, issue in issues.items() if issue["severity"] == 2] == [7, 8]
    assert issues[7]["code"] == issues[8]["code"] == "source_limit"
    start = unknown.index("missing")
    assert issues[0] == {"range": {"start": point(unknown, start), "end": point(unknown, start + 1)},
                         "message": "unknown function", "code": "name", "severity": 1, "source": "ocheck"}
    assert issues[3]["code"] == "range" and "zero" in issues[3]["message"]
    assert issues[11]["message"] == "missing main"
    assert issues[11]["range"]["start"] == issues[11]["range"]["end"] == point("", 0)


def broken_peer(server):
    # A broken, malformed or stale reply cannot clear diagnostics as a
    # successful check. Navigation still works and the stream stays retired.
    for answer in (b"", b"{}\n", b"!" * 3072,
                   b'{"schema":"oil.check.v1","ok":true,"sourceBytes":0,"diagnostics":[]}\n'):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp, socket.socket(socket.AF_UNIX) as sock:
            path = os.path.join(tmp, "bad")
            sock.bind(path)
            sock.listen()
            sock.settimeout(5)
            with subprocess.Popen([*server, "--check", path], stdin=-1, stdout=-1, stderr=-1) as p:
                try:
                    with sock.accept()[0] as peer:
                        peer.settimeout(5)
                        p.stdin.write(init + opened(valid))
                        p.stdin.flush()
                        with peer.makefile("rb") as source:
                            assert source.read(len(packet(valid))) == packet(valid)
                        if answer:
                            peer.sendall(answer)
                    out, err = p.communicate(changed(unknown, 2) + query(9) + finish, timeout=8)
                    assert p.returncode == 0 and not err
                    _, first, second, symbols, _ = parse(out, diagnostics=True)
                    for note in (first, second):
                        assert note["params"]["diagnostics"][0]["code"] == "checker_unavailable"
                    assert symbols["result"][0]["name"] == "main"
                finally:
                    if p.poll() is None:
                        p.kill()


data = traffic()
reference = None
for target, runner in targets:
    server = [*runner, Path(folder, target)]
    checker = [*runner, Path(folder, "checker-" + target)]
    stream(checker, [*runner, Path(folder, "ocheck-" + target)])
    with listener(checker) as path:
        wire = subprocess.check_output([*server, "--check", path], input=data, timeout=30)
    verify_wire(wire)
    if reference is None:
        reference = subprocess.check_output(["tools/olsp/checked.sh", server[-1], checker[-1]],
                                            input=data, timeout=30)
    assert wire == reference, "diagnostics differ between launcher and targets"
    broken_peer(server)
print(f"olsp persistent diagnostics passed on {len(targets)} target(s)")
