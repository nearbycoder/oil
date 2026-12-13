"""Exercise Oil nonblocking SQL on the available Linux targets."""
import http.client
import os
import select
import signal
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
def service(program, database, count, slots=2, timeout=5000, http_ms=10000, queue=None, process=False):
    args = [*program, "0", str(count), str(http_ms), str(slots), str(timeout), *database]
    if queue is not None:
        args.append(str(queue))
    server = subprocess.Popen(args, stdout=subprocess.PIPE)
    try:
        assert select.select([server.stdout], [], [], 10)[0], args
        port = int(server.stdout.readline())
        yield (port, server) if process else port
        assert server.wait(10) == 0, args
    finally:
        if server.poll() is None:
            server.kill()
        server.wait()
        server.stdout.close()


def send(port, path, body=None, head=False, method=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    conn.request(method or ("HEAD" if head else "GET" if body is None else "POST"), path, body)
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


def result_bytes(pg, value):
    if pg:
        packets = [(b"1", b""), (b"2", b""), (b"T", b"\0\1x\0" + bytes(18)),
                   (b"D", b"\0\1" + struct.pack(">I", len(value)) + value),
                   (b"C", b"SELECT 1\0"), (b"Z", b"I")]
        return b"".join(tag + struct.pack(">I", len(body) + 4) + body for tag, body in packets)
    data = (bytes([len(value)]) if len(value) < 251 else b"\xfc" + struct.pack("<H", len(value))) + value
    packets = [b"\1", COLUMN, EOF, b"\0\0" + data, EOF]
    return b"".join(len(body).to_bytes(3, "little") + bytes([seq]) + body
                    for seq, body in enumerate(packets, 1))


def success(peer, pg, value):
    peer.sendall(result_bytes(pg, value))
    if not pg:
        assert my_read(peer, 0) == struct.pack("<BI", 25, 42)


def fragments(notes, engine):
    pg = engine == "pg"
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, socket.socket(socket.AF_UNIX) as listener:
        path = tmp + "/db"
        listener.bind(path)
        listener.listen(2)
        listener.settimeout(8)
        database = [engine, path, "test", "db"]
        cuts = [1, 6, 13, 19, 42, 47, 53, 4095, 4096, 4097]
        with service(notes, database, len(cuts) + 5, slots=1) as port:
            split = send(port, "/notes/split")
            with accept(listener, pg) as peer:
                statement(peer, pg, b"split")
                binary = bytes(range(256)) * 31
                data = result_bytes(pg, binary)
                start = 0
                for end in cuts:
                    peer.sendall(data[start:end])
                    health(port)  # Force progress on another socket between fragments.
                    start = end
                peer.sendall(data[start:])
                if not pg:
                    assert my_read(peer, 0) == struct.pack("<BI", 25, 42)
                reply(split, body=binary)

                # A complete 64 KiB row packet is valid SQL but exceeds
                # the HTTP response limit. This session must remain usable.
                exact = send(port, "/notes/exact")
                statement(peer, pg, b"exact")
                success(peer, pg, b"z" * (65536 - (6 if pg else 5)))
                reply(exact, 503)
                reused = send(port, "/notes/reused")
                statement(peer, pg, b"reused")
                success(peer, pg, b"ok")
                reply(reused, body=b"ok")

                # One byte past the packet limit retires the connection.
                oversized = send(port, "/notes/oversized")
                statement(peer, pg, b"oversized")
                peer.sendall(b"D" + struct.pack(">I", 65541) if pg else b"\1\0\1\1")
                reply(oversized, 503)
                assert peer.recv(1) == b""
            extra = send(port, "/notes/extra")
            with accept(listener, pg) as peer:
                statement(peer, pg, b"extra")
                peer.sendall(result_bytes(pg, b"unexpected") + b"x")
                reply(extra, 503)
    print(engine, "fragmented binary data, 64 KiB boundary and trailing data passed", flush=True)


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


def queue_fixture(notes, engine):
    pg = engine == "pg"
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, socket.socket(socket.AF_UNIX) as listener:
        path = tmp + "/db"
        listener.bind(path)
        listener.listen(8)
        listener.settimeout(8)
        database = [engine, path, "test", "db"]

        invalid = subprocess.run([*notes, "0", "1", "5000", "2", "5000", *database, "7"],
                                 capture_output=True, timeout=5)
        assert invalid.returncode and (invalid.stdout + invalid.stderr).strip() == b"notes failed 22", invalid

        # Cancel an older waiting job, fill the hole and confirm that
        # admission still follows ticket order. HTTP responses in between
        # overwrite the application's shared parameter and response scratch.
        with service(notes, database, 8, slots=1, queue=2) as port:
            slow = send(port, "/notes/slow")
            with accept(listener, pg) as peer:
                statement(peer, pg, b"slow")
                gone = send(port, "/notes/gone")
                health(port)
                first = send(port, "/notes/first")
                reply(send(port, "/notes/full"), 503)
                gone.close()
                health(port)
                body = b"q" * 4096
                last = send(port, "/notes/last", body)
                health(port)
                assert not select.select([peer, listener, first.sock, last.sock], [], [], 0)[0]
                success(peer, pg, b"slow")
                reply(slow, body=b"slow")
                statement(peer, pg, b"first")
                success(peer, pg, b"first")
                reply(first, body=b"first")
                statement(peer, pg, b"last", body)
                if pg:
                    control_reply(peer, pg, b"INSERT 0 1", False)
                else:
                    my_message(peer, 1, struct.pack("<BBBHH", 0, 1, 0, 2, 0))
                    assert my_read(peer, 0) == struct.pack("<BI", 25, 42)
                reply(last, 201)
                assert peer.recv(1) == b""

        # Discard the active job. The queued request may open a new
        # connection but cannot inherit stale replies or replay its predecessor.
        with service(notes, database, 5, slots=1, queue=1) as port:
            active = send(port, "/notes/lost", b"write")
            with accept(listener, pg) as peer:
                statement(peer, pg, b"lost", b"write")
                queued = send(port, "/notes/next")
                health(port)
                active.close()
                assert peer.recv(1) == b""
            with accept(listener, pg) as peer:
                statement(peer, pg, b"next")
                success(peer, pg, b"next")
                reply(queued, body=b"next")
                # A stale idle session with unsolicited data must not
                # receive a new command.
                peer.sendall(b"x")
                fresh = send(port, "/notes/fresh")
                with accept(listener, pg) as new:
                    statement(new, pg, b"fresh")
                    success(new, pg, b"ok")
                    reply(fresh, body=b"ok")
            health(port)

        # Stop the actual event loop past the SQL deadline. A ready
        # reply cannot extend it and the queued write must never be sent.
        with service(notes, database, 4, 1, 600, queue=1, process=True) as (port, server):
            active = send(port, "/notes/late")
            with accept(listener, pg) as peer:
                statement(peer, pg, b"late")
                queued = send(port, "/notes/blocked", b"must not run")
                health(port)
                server.send_signal(signal.SIGSTOP)
                try:
                    assert os.WIFSTOPPED(os.waitpid(server.pid, os.WUNTRACED)[1])
                    peer.sendall(result_bytes(pg, b"too late"))
                    time.sleep(0.75)
                finally:
                    server.send_signal(signal.SIGCONT)
                reply(active, 503)
                reply(queued, 503)
                health(port)
                assert not select.select([listener], [], [], 0)[0], "expired job connected"

        # A connect error while promoting a waiter is one completion.
        # Restoring the listener is unnecessary for independent routes.
        with service(notes, database, 4, slots=1, queue=1) as port:
            active = send(port, "/notes/active")
            with accept(listener, pg) as peer:
                statement(peer, pg, b"active")
                queued = send(port, "/notes/queued")
                health(port)
                listener.close()
                peer.close()
                reply(active, 503)
                reply(queued, 503)
                health(port)
    print(engine, "FIFO admission, queued write ownership, disconnects, stalls and queued errors passed", flush=True)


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
             "closed": 32, "lost": 32, "idle": 110, "timeout": 110, "pressure": 0}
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
                    elif mode == "pressure":
                        update = b"UPDATE oil_tx SET k=k"
                        if pg:
                            control(peer, pg, update)
                            control_reply(peer, pg, b"UPDATE 0", True)
                        else:
                            assert my_read(peer, 0) == bytes([22]) + update
                            my_message(peer, 1, struct.pack("<BIHHBH", 0, 42, 0, 0, 0, 0))
                            assert my_read(peer, 0) == struct.pack("<BIBI", 23, 42, 0, 1)
                            my_message(peer, 1, struct.pack("<BBBHH", 0, 0, 0, 3, 0))
                            assert my_read(peer, 0) == struct.pack("<BI", 25, 42)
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

    def run(sql):
        result = subprocess.run([*query, *database, sql], capture_output=True, timeout=15)
        assert result.returncode == 0, (sql, result)
        return result.stdout

    def command(sql):
        actual = run(sql)
        assert actual == b"command\n", (sql, actual)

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
    with service(notes, database, 11) as port:
        reply(send(port, title, value), 201)
        reply(send(port, title), body=value)
        reply(send(port, title, head=True))
        reply(send(port, "/notes/missing"), 404)
        reply(send(port, title, b"duplicate"), 503)
        reply(send(port, title), body=value)
        replacement = "O'il ✓".encode()
        for _ in range(2):
            reply(send(port, title, replacement, method="PUT"), 204)
        reply(send(port, title), body=replacement)
        reply(send(port, "/notes/new", value, method="PUT"), 204)
        reply(send(port, "/notes/new"), body=value)

    # Eight simultaneous clients share two connections. Check each
    # durable value through the service and an independent session.
    values = [(f"batch{i}", (f"payload{i}" * 400).encode()) for i in range(8)]
    with service(notes, database, 16, slots=2, queue=6) as port:
        writes = [send(port, "/notes/" + name, body, method="PUT") for name, body in values]
        for conn in reversed(writes):
            reply(conn, 204)
        reads = [(send(port, "/notes/" + name), body) for name, body in values]
        for conn, body in reversed(reads):
            reply(conn, body=body)
    for name, body in values:
        assert run(f"SELECT body FROM oil_notes WHERE title='{name}'") == body

    command("ALTER TABLE oil_notes RENAME TO originals")
    command("INSERT INTO originals VALUES ('slow', 'slow'), ('fast', 'fast'), ('id', 'id')")
    delay = ("(SELECT body FROM pg_sleep(1))" if pg else "IF(SLEEP(1)=0,body,NULL)")
    ident = "CAST(pg_backend_pid() AS text)" if pg else "CAST(CONNECTION_ID() AS CHAR)"
    command("CREATE VIEW oil_notes AS SELECT title, CASE WHEN title='slow' THEN " +
            delay + " WHEN title='id' THEN " + ident + " ELSE body END AS body FROM originals")
    with service(notes, database, 3) as port:
        slow = send(port, "/notes/slow")
        health(port)
        reply(send(port, "/notes/fast"), body=b"fast")
        assert not select.select([slow.sock], [], [], 0)[0], "slow query finished before fast query"
        reply(slow, body=b"slow")
    # Only terminate the known backend from this disposable cluster.
    # A queued request must recover on a fresh session with a new ID.
    def backend(port):
        conn = send(port, "/notes/id")
        try:
            response = conn.getresponse()
            assert response.status == 200
            return int(response.read())
        finally:
            conn.close()

    with service(notes, database, 5, slots=1, queue=1) as port:
        old = backend(port)
        slow = send(port, "/notes/slow")
        fast = send(port, "/notes/fast")
        health(port)
        active = (f"SELECT count(*) FROM pg_stat_activity WHERE pid={old} AND state='active'" if pg else
                  f"SELECT count(*) FROM information_schema.processlist WHERE id={old} AND command<>'Sleep'")
        assert run(active) == b"1", "backend not running slow query"
        if pg:
            assert run(f"SELECT pg_terminate_backend({old})") == b"t"
        else:
            command(f"KILL CONNECTION {old}")
        reply(slow, 503)
        reply(fast, body=b"fast")
        assert backend(port) != old
    print(database[0], "live eight-client writes and reads, replacement, backend loss and FIFO recovery passed", flush=True)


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
            fragments(program, engine)
            queue_fixture(program, engine)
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
