"""Exercise Oil nonblocking SQL on the available Linux targets."""
import http.client
import os
import select
import socket
import struct
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
WEB = HERE.parent
sys.path.insert(0, str(WEB / "tests"))
from sql import my_message, my_read, mysql, pg_message, pg_read, postgres
from verify import HTTP, LIBS, SERVER, build

SQL = [WEB / (name + ".oil") for name in ("sql", "postgres", "mysql")]
COLUMN = bytes(6) + b"\x0c" + bytes(6) + b"\xfd" + bytes(5)
EOF = b"\xfe\0\0\x02\0"
HELLO = (b"\x0a8.4\0" + bytes(13) + b"\xff\xff" + bytes(3) + b"\xff\xff" +
         bytes(24) + b"caching_sha2_password\0")


@contextmanager
def service(program, database, count, slots=2, timeout=5000, http_ms=10000):
    args = [*program, "0", str(count), str(http_ms), str(slots), str(timeout), *database]
    server = subprocess.Popen(args, stdout=subprocess.PIPE)
    try:
        assert select.select([server.stdout], [], [], 10)[0], args
        port = int(server.stdout.readline())
        yield port
        assert server.wait(10) == 0, args
    finally:
        if server.poll() is None:
            server.kill()
        server.wait()
        server.stdout.close()


def send(port, path, body=None, head=False):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    conn.request("HEAD" if head else "GET" if body is None else "POST", path, body)
    return conn


def reply(conn, status=200, body=b""):
    try:
        response = conn.getresponse()
        actual = response.read()
        assert response.status == status and actual == body, (response.status, actual[:100])
    finally:
        conn.close()


def health(port):
    reply(send(port, "/health"), body=b"ok\n")


def accept(listener, pg, port=None):
    peer, _ = listener.accept()
    peer.settimeout(8)
    if pg:
        assert pg_read(peer) == b"\0\x03\0\0user\0test\0database\0db\0client_encoding\0UTF8\0\0"
        peer.sendall(b"R\0")
        if port:
            health(port)  # Login header is still incomplete.
        peer.sendall(b"\0\0\x08" + bytes(4))
        pg_message(peer, b"Z", b"I")
    else:
        packet = len(HELLO).to_bytes(3, "little") + b"\0" + HELLO
        peer.sendall(packet[:2])
        if port:
            health(port)
        peer.sendall(packet[2:])
        assert my_read(peer, 1)[32:] == b"test\0\0db\0caching_sha2_password\0"
        my_message(peer, 2, b"\0\0\0\2\0\0\0")
    return peer


def statement(peer, pg, *values):
    write = len(values) == 2
    query = (b"INSERT INTO oil_notes(title,body) VALUES(" + (b"$1,$2" if pg else b"?,?") + b")"
             if write else b"SELECT body FROM oil_notes WHERE title = " + (b"$1" if pg else b"?"))
    if pg:
        assert pg_read(peer, b"P") == b"\0" + query + bytes(3)
        args = b"".join(struct.pack(">I", len(value)) + value for value in values)
        assert pg_read(peer, b"B") == bytes(4) + struct.pack(">H", len(values)) + args + bytes(2)
        assert pg_read(peer, b"D") == b"P\0"
        assert pg_read(peer, b"E") == bytes(5)
        assert pg_read(peer, b"S") == b""
    else:
        assert my_read(peer, 0) == b"\x16" + query
        packets = [struct.pack("<BIHHBH", 0, 42, int(not write), len(values), 0, 0)]
        packets += [COLUMN] * len(values) + [EOF]
        if not write:
            packets.extend([COLUMN, EOF])
        for seq, packet in enumerate(packets, 1):
            my_message(peer, seq, packet)
        args = b"".join((bytes([len(v)]) if len(v) < 251 else b"\xfc" + struct.pack("<H", len(v)))
                        + v for v in values)
        assert my_read(peer, 0) == (struct.pack("<BIBI", 23, 42, 0, 1) +
                                    b"\0\1" + b"\xfd\0" * len(values) + args)


def success(peer, pg, value):
    if pg:
        pg_message(peer, b"1")
        pg_message(peer, b"2")
        pg_message(peer, b"T", b"\0\1x\0" + bytes(18))
        pg_message(peer, b"D", b"\0\1" + struct.pack(">I", len(value)) + value)
        pg_message(peer, b"C", b"SELECT 1\0")
        pg_message(peer, b"Z", b"I")
    else:
        data = (bytes([len(value)]) if len(value) < 251 else b"\xfc" + struct.pack("<H", len(value))) + value
        for seq, packet in enumerate([b"\1", COLUMN, EOF, b"\0\0" + data, EOF], 1):
            my_message(peer, seq, packet)
        assert my_read(peer, 0) == struct.pack("<BI", 25, 42)


def fixture(notes, engine):
    pg = engine == "pg"
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, socket.socket(socket.AF_UNIX) as listener:
        path = tmp + "/db"
        listener.bind(path)
        listener.listen(8)
        listener.settimeout(8)
        database = [engine, path, "test", "db"]
        with service(notes, database, 10) as port:
            slow = send(port, "/notes/slow")
            with accept(listener, pg, port) as first:
                statement(first, pg, b"slow")
                fast = send(port, "/notes/fast")
                with accept(listener, pg) as second:
                    statement(second, pg, b"fast")
                    reply(send(port, "/notes/full"), 503)
                    health(port)  # Both SQL queries have been received and are stalled.
                    value = b"a" * 6000
                    success(second, pg, value)
                    reply(fast, body=value)
                    reused = send(port, "/notes/reused")
                    statement(second, pg, b"reused")
                    success(second, pg, b"reused")
                    reply(reused, body=b"reused")
                    success(first, pg, b"slow")
                    reply(slow, body=b"slow")

                    # Simulate a lost reply after a write could have committed.
                    body = b"x" * 4096
                    write = send(port, "/notes/title", body)
                    statement(first, pg, b"title", body)
                    first.close()
                    reply(write, 503)
                    assert not select.select([listener, second], [], [], 0)[0], "uncertain write replayed"

                    gone = send(port, "/notes/gone")
                    statement(second, pg, b"gone")
                    gone.close()
                    assert second.recv(1) == b"", "disconnected HTTP peer retained SQL session"

            # A malformed response retires only its own slot.
            malformed = send(port, "/notes/malformed")
            with accept(listener, pg) as bad:
                statement(bad, pg, b"malformed")
                bad.sendall(b"1\0\0\0\3" if pg else b"\x01\x00\x00\x07\x00")
                reply(malformed, 503)
            fresh = send(port, "/notes/fresh")
            with accept(listener, pg) as peer:
                statement(peer, pg, b"fresh")
                success(peer, pg, b"new session")
                reply(fresh, body=b"new session")

        # Exercise every runtime slot (eight HTTP and eight SQL) and
        # the poll-table tail. Deliver each value in reverse submit order.
        with service(notes, database, 8, slots=8) as port, ExitStack() as stack:
            pending = []
            for index in range(8):
                title = f"key{index}"
                conn = send(port, "/notes/" + title)
                peer = stack.enter_context(accept(listener, pg))
                statement(peer, pg, title.encode())
                pending.append((conn, peer, title.encode()))
            for conn, peer, value in reversed(pending):
                success(peer, pg, value)
                reply(conn, body=value)

        # A SQL deadline returns an HTTP error. An earlier HTTP deadline
        # cancels the SQL ticket and closes the HTTP stream independently.
        for sql_ms, web_ms in ((600, 5000), (5000, 600)):
            with service(notes, database, 2, 1, sql_ms, web_ms) as port:
                waiting = send(port, "/notes/wait")
                with accept(listener, pg) as peer:
                    statement(peer, pg, b"wait")
                    health(port)
                    if sql_ms < web_ms:
                        reply(waiting, 503)
                    else:
                        try:
                            waiting.getresponse()
                            raise AssertionError("expected HTTP deadline close")
                        except http.client.RemoteDisconnected:
                            waiting.close()
                    assert peer.recv(1) == b"", "deadline retained SQL peer"
    print(engine, "slow login/query, pool reuse, admission, cancellation and no replay passed", flush=True)


def control(peer, pg, query):
    if pg:
        assert pg_read(peer, b"P") == b"\0" + query + bytes(3)
        assert pg_read(peer, b"B") == bytes(8)
        assert pg_read(peer, b"D") == b"P\0"
        assert pg_read(peer, b"E") == bytes(5)
        assert pg_read(peer, b"S") == b""
    else:
        assert my_read(peer, 0) == b"\x03" + query


def control_reply(peer, pg, query, active):
    if pg:
        pg_message(peer, b"1")
        pg_message(peer, b"2")
        pg_message(peer, b"n")
        pg_message(peer, b"C", query + b"\0")
        if active is not None:
            pg_message(peer, b"Z", b"T" if active else b"I")
    else:
        flags = 3 if active else 2
        my_message(peer, 1, struct.pack("<BBBHH", 0, 0, 0, flags, 0))


def transaction_fixture(program, engine):
    pg = engine == "pg"
    wrong = 71 if pg else 95
    cases = {"commit": 0, "rollback": 0, "bad-start": wrong, "bad-end": wrong,
             "closed": 32, "lost": 32, "idle": 110, "timeout": 110}
    if pg:
        cases["wrong-tag"] = 71
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, socket.socket(socket.AF_UNIX) as listener:
        path = tmp + "/db"
        listener.bind(path)
        listener.listen(1)
        listener.settimeout(8)
        for mode, expected in cases.items():
            command = [*program, engine, path, "test", "db", mode]
            proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                with accept(listener, pg) as peer:
                    control(peer, pg, b"START TRANSACTION")
                    control_reply(peer, pg, b"START TRANSACTION", mode != "bad-start")
                    if mode in ("closed", "idle"):
                        assert select.select([proc.stdout], [], [], 5)[0]
                        assert proc.stdout.readline() == b"waiting\n"
                        if mode == "closed":
                            peer.close()
                        else:
                            time.sleep(1.1)  # The deadline includes idle time between jobs.
                        proc.stdin.write(b"1")
                        proc.stdin.flush()
                    elif mode != "bad-start":
                        end = b"ROLLBACK" if mode == "rollback" else b"COMMIT"
                        control(peer, pg, end)
                        if mode == "lost":
                            peer.close()
                        elif mode == "wrong-tag":
                            control_reply(peer, pg, b"ROLLBACK", None)
                        elif mode != "timeout":
                            control_reply(peer, pg, end, mode == "bad-end")
                    output, _ = proc.communicate(timeout=5)
                    if expected:
                        assert proc.returncode and output.strip() == f"async transactions failed {expected}".encode(), (mode, output)
                    else:
                        assert proc.returncode == 0 and output == b"async transactions passed\n", (mode, output)
                    if peer.fileno() != -1:
                        assert peer.recv(1) == b"", "unexpected additional command"
                    assert not select.select([listener], [], [], 0)[0], "reconnected during transaction"
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
    print(engine, "control status, deadlines, lost commit and no reconnect passed", flush=True)


def live(notes, query, rows, transactions, database):
    pg = database[0] == "pg"

    def command(sql):
        result = subprocess.run([*query, *database, sql], check=True, capture_output=True, timeout=15)
        assert result.stdout == b"command\n", result

    fields = ", ".join(f"${i}::text" if pg else "CAST(? AS CHAR)" for i in range(1, 8))
    grid = f"SELECT {fields}, n FROM (SELECT -19 AS n UNION ALL SELECT 42) AS nums ORDER BY n"
    result = subprocess.run([*rows, *database, grid], check=True, capture_output=True, timeout=15)
    assert result.stdout == b"async rows passed\n", result
    command("CREATE TABLE oil_tx(k varchar(64) PRIMARY KEY)")
    result = subprocess.run([*transactions, *database], capture_output=True, timeout=15)
    assert result.returncode == 0 and result.stdout == b"async transactions passed\n", result
    # An independent, freshly connected reader must see only the committed row.
    result = subprocess.run([*query, *database, "SELECT k FROM oil_tx"], capture_output=True, timeout=15)
    assert result.returncode == 0 and result.stdout == b"Oil's commit", result
    print(database[0], "live transaction isolation, commit, rollback, reuse and failure recovery passed", flush=True)
    command("CREATE TABLE oil_notes(title varchar(256) primary key, body text)")
    title = "/notes/" + quote("a/b' OR 1=1 --", safe="")
    value = "Oil ✓".encode()
    with service(notes, database, 6) as port:
        reply(send(port, title, value), 201)
        reply(send(port, title), body=value)
        reply(send(port, title, head=True))
        reply(send(port, "/notes/missing"), 404)
        reply(send(port, title, b"duplicate"), 503)
        reply(send(port, title), body=value)

    command("ALTER TABLE oil_notes RENAME TO originals")
    command("INSERT INTO originals VALUES ('slow', 'slow'), ('fast', 'fast')")
    delay = ("(SELECT body FROM pg_sleep(1))" if pg else "IF(SLEEP(1)=0,body,NULL)")
    command("CREATE VIEW oil_notes AS SELECT title, CASE WHEN title='slow' THEN " +
            delay + " ELSE body END AS body FROM originals")
    with service(notes, database, 3) as port:
        slow = send(port, "/notes/slow")
        health(port)
        reply(send(port, "/notes/fast"), body=b"fast")
        assert not select.select([slow.sock], [], [], 0)[0], "slow query finished before fast query"
        reply(slow, body=b"slow")
    print(database[0], "live concurrent HTTP, seven bindings, two rows and stale tickets passed", flush=True)


def verify(directory):
    notes = build(directory, "notes", [*LIBS[:-1], *SERVER[:2], WEB / "pool.oil", *SQL,
                                        HERE / "pool.oil", HERE / "http.oil", HERE / "notes.oil"])
    query = build(directory, "query", [HTTP / "core.oil", *SQL, WEB / "examples/query.oil"])
    rows = build(directory, "rows", [HTTP / "core.oil", *SQL, HERE / "pool.oil", HERE / "rows.oil"])
    transactions = build(directory, "transactions",
                         [HTTP / "core.oil", *SQL, HERE / "pool.oil", HERE / "transactions.oil"])
    for cpu, program in notes.items():
        print("Testing async SQL on Linux", cpu, flush=True)
        for engine in ("pg", "mysql"):
            fixture(program, engine)
            transaction_fixture(transactions[cpu], engine)
        for name, server in (("OIL_TEST_POSTGRES", postgres), ("OIL_TEST_MYSQL", mysql)):
            if os.environ.get(name):
                base = Path(os.environ[name]).resolve()
                with tempfile.TemporaryDirectory(dir="/tmp") as tmp, server(base, Path(tmp)) as database:
                    live(program, query[cpu], rows[cpu], transactions[cpu], database)
            else:
                print(name, "unset, live test skipped")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable Python assertions")
    with tempfile.TemporaryDirectory() as work:
        verify(Path(work).resolve())
