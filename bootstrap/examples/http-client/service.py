"""One opt-in HTTP service for the Oil client. Only connect to its loopback port."""
import select
import socket
import subprocess
import sys
import time
from contextlib import contextmanager


TAG = b'"rev,1"'
HINT = b"HTTP/1.1 103 Early Hints\r\n\r\n"
OK = b"HTTP/1.1 200 OK\r\n"
CACHED = b"HTTP/1.1 304 Not Modified\r\n"
PAYLOAD = bytes(range(256)) * 256


@contextmanager
def launch(command):
    with subprocess.Popen([*command, "--loopback"], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0) as proc:
        try:
            if not select.select([proc.stdout], [], [], 5)[0]:
                raise TimeoutError("no client port")
            port = int(proc.stdout.readline(7))
            assert 0 < port <= 65535
            yield proc, port
        finally:
            if proc.poll() is None:
                proc.kill()


def requests(tag):
    return (
        b"HEAD /blob HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n",
        b"GET /blob HTTP/1.1\r\nHost: 127.0.0.1\r\nIf-Match: " + tag + b"\r\n\r\n",
        b"GET /blob HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\nIf-None-Match: "
        + tag + b"\r\n\r\n",
    )


def replies(body, tag=TAG):
    fields = b"ETag: " + tag + b"\r\nContent-Length: %d\r\n\r\n" % len(body)
    return OK + fields, OK + fields + body, CACHED + b"ETag: " + tag + b"\r\n\r\n"


def check(proc, body, error):
    output, diagnostic = proc.communicate(timeout=5)
    if error is None:
        assert proc.returncode == 0 and not diagnostic, (proc.returncode, diagnostic)
        assert output == body, (len(output), len(body))
    else:
        assert proc.returncode == 1 and not output, (proc.returncode, diagnostic, len(output))
        assert diagnostic.endswith(b" %d\n" % error), (error, diagnostic)


def serve(command, responses, *, body=b"", tag=TAG, error=None):
    with launch(command) as (proc, port), socket.socket(socket.AF_INET, socket.SOCK_STREAM) as peer:
        peer.settimeout(5)
        peer.connect(("127.0.0.1", port))
        with peer.makefile("rb") as incoming:
            for expected, response in zip(requests(tag), responses):
                actual = incoming.read(len(expected))
                assert actual == expected, (actual, expected)
                peer.sendall(response)
            peer.shutdown(socket.SHUT_WR)
            check(proc, body, error)
            # No retry, redirect, or request after the failed step.
            assert incoming.read(1) == b""


def success(command):
    # Maximum decoded body, extensions, binary chunk boundaries, declared
    # trailer and four informational replies in one write with the HEAD.
    head, _, cached = replies(PAYLOAD)
    wire = (OK + b'eTaG: "rev,1"\r\nTransfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n'
            + b"1;first=yes\r\n" + PAYLOAD[:1] + b"\r\nffff\r\n" + PAYLOAD[1:]
            + b"\r\n0\r\nX-End: yes\r\n\r\n")
    serve(command, (HINT * 4 + head, wire, cached), body=PAYLOAD)
    # A different representation and tag must appear verbatim on the wire.
    for body, tag in ((b"", b'""'), (b"\0\r\n\xffabc" * 701, b'"' + b"x" * 62 + b'"')):
        head, get, _ = replies(body, tag)
        # Two required and 30 optional fields, exactly 8192 metadata bytes.
        fields = b"X: v\r\n" * 29 + b"X: "
        padding = b"x" * (8192 - len(head) - len(fields) - 2)
        head = OK + fields + padding + b"\r\n" + head[len(OK):]
        cached = CACHED + b"ETag: " + tag + b"\r\nContent-Length: %d\r\n\r\n" % len(body)
        serve(command, (head, HINT + get, HINT + cached), body=body, tag=tag)


def failures(command):
    head, get, cached = replies(b"one")
    wrong = b'"rev,2"'
    cases = [
        ((b"",), 15),
        ((HINT,), 15),
        ((HINT * 5,), 30),
        ((b"HTTP/1.1 101 Switch\r\n\r\n",), 10),
        ((b"HTTP/1.1 20x Bad\r\n\r\n",), 27),
        ((b"HTTP/1.1 302 Found\r\nLocation: http://example.invalid/\r\n\r\n",), 302),
        ((OK + b"Content-Length: 3\r\n\r\n",), 12),
        ((OK + b'ETag: "rev,1"\r\n\r\n',), 12),
        ((OK + b'ETag: "a"\r\n' + head[len(OK):],), 13),
        ((head.replace(TAG, b'W/"weak"'),), 33),
        ((head.replace(TAG, b'"x", "y"'),), 33),
        ((head.replace(TAG, b'"' + b"a" * 63 + b'"'),), 33),
        ((head.replace(b": 3", b": 65537"),), 9),
        ((OK + b"X: v\r\n" * 33 + b"\r\n",), 6),
        ((OK.ljust(8193, b"x"),), 11),
        ((OK + b"Connection: close\r\n" + head[len(OK):],), 31),
        ((head, b"HTTP/1.1 412 Precondition Failed\r\nContent-Length: 0\r\n\r\n"), 412),
        ((head, get.replace(TAG, wrong)), 34),
        ((head, get[:-1]), 15),
        ((head, OK + b'ETag: "rev,1"\r\n\r\none'), 31),
        ((head, replies(b"four")[1]), 35),
        ((head, OK + b"Content-Length: 1\r\nTransfer-Encoding: chunked\r\n\r\n"), 8),
        ((head, OK + b"Transfer-Encoding: chunked\r\n\r\n10001\r\n"), 9),
        ((head, OK + b"Transfer-Encoding: chunked\r\n\r\n2\r\nxy!"), 14),
        ((head, OK + b"Transfer-Encoding: chunked\r\n\r\n0\r\nX-End: no\r\n\r\n"), 17),
        ((head, get, b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"), 200),
        ((head, get, cached.replace(TAG, wrong)), 34),
        ((head, get, CACHED + b"Content-Length: 4\r\n" + cached[len(CACHED):]), 35),
        ((head, get, cached + b"unexpected"), 32),
    ]
    for responses, code in cases:
        serve(command, responses, error=code)
    return len(cases)


def deadlines(command):
    with launch(command) as (proc, port):
        check(proc, b"", 366)
    with launch(command) as (proc, port), socket.socket(socket.AF_INET, socket.SOCK_STREAM) as peer:
        peer.settimeout(5)
        peer.connect(("127.0.0.1", port))
        with peer.makefile("rb") as incoming:
            head, get, _ = requests(TAG)
            assert incoming.read(len(head)) == head
            # Keep making progress across two requests beyond the two-second
            # total budget. A per-read or per-request timeout would run longer.
            start = time.monotonic()
            peer.sendall(OK)
            assert not select.select([peer], [], [], 1.1)[0]
            peer.sendall(replies(b"one")[0][len(OK):])
            assert incoming.read(len(get)) == get
            for byte in replies(b"one")[1]:
                if select.select([peer], [], [], 0.1)[0]:
                    break
                peer.sendall(bytes([byte]))
            check(proc, b"", 366)
            elapsed = time.monotonic() - start
            assert 1.5 < elapsed < 2.9, elapsed


def main(args):
    if not __debug__:
        raise SystemExit("enable Python assertions to check the client")
    if len(args) < 2 or args[0] != "--loopback" or args[1:] == ["--test"]:
        raise SystemExit("usage: service.py --loopback [--test] CLIENT")
    if args[1] == "--test" and len(args) > 2:
        command = args[2:]
        success(command)
        count = failures(command)
        deadlines(command)
        print(f"Verified three binary downloads, {count} rejected exchanges and two deadlines")
    elif len(args) == 2:
        serve(args[1:], replies(PAYLOAD), body=PAYLOAD)
        print(f"Verified HEAD, GET and conditional GET for {len(PAYLOAD)} bytes")
    else:
        raise SystemExit("expected a client executable")


if __name__ == "__main__":
    main(sys.argv[1:])
