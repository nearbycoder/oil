"""Protocol fixtures always run. Optional engines use temporary socket-only clusters."""
from contextlib import contextmanager
import http.client
import os
from pathlib import Path
import pwd
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

PROGRAM, LOOKUP, *PREFIX = sys.argv[1:]
CLI = [*PREFIX, PROGRAM]
USER = pwd.getpwuid(os.getuid()).pw_name


def recv(peer, count):
    buf = b""
    while len(buf) < count:
        chunk = peer.recv(count - len(buf))
        assert chunk, (len(buf), count)
        buf += chunk
    return buf


def pg_message(peer, tag, body=b""):
    peer.sendall(tag)
    peer.sendall(struct.pack(">I", len(body) + 4) + body)


def pg_read(peer, tag=b""):
    assert recv(peer, len(tag)) == tag
    return recv(peer, int.from_bytes(recv(peer, 4), "big") - 4)


def pg_peer(peer, mode):
    startup = pg_read(peer)
    assert startup == b"\0\x03\0\0user\0test\0database\0db\0client_encoding\0UTF8\0\0"
    if mode == "unsupported":
        return pg_message(peer, b"R", struct.pack(">I", 10))
    pg_message(peer, b"R", b"\0" * 4)
    pg_message(peer, b"Z", b"I")
    assert pg_read(peer, b"P") == b"\0SELECT $1\0\0\0"
    data = b"oil' ? $1"
    assert pg_read(peer, b"B") == b"\0" * 5 + b"\1" + struct.pack(">I", len(data)) + data + b"\0\0"
    assert pg_read(peer, b"D") == b"P\0"
    assert pg_read(peer, b"E") == b"\0" * 5
    assert pg_read(peer, b"S") == b""
    if mode == "truncated":
        return peer.sendall(b"1\0\0")
    if mode == "large":
        return peer.sendall(b"1" + struct.pack(">I", 65541))
    pg_message(peer, b"1")
    pg_message(peer, b"2")
    pg_message(peer, b"T", b"\0\1x\0" + bytes(18))
    pg_message(peer, b"D", b"\0\1" + struct.pack(">I", len(data)) + data)
    pg_message(peer, b"C", b"SELECT 1\0")
    pg_message(peer, b"Z", b"I")
    assert pg_read(peer, b"X") == b""


def my_message(peer, seq, packet):
    peer.sendall(len(packet).to_bytes(3, "little") + bytes([seq]))
    peer.sendall(packet)


def my_read(peer, seq):
    n = int.from_bytes(recv(peer, 3), "little")
    assert recv(peer, 1) == bytes([seq])
    return recv(peer, n)


def my_peer(peer, mode):
    hello = (b"\x0a8.4\0" + bytes(13) + b"\xff\xff" + bytes(3) + b"\xff\xff" +
             bytes(24) + b"caching_sha2_password\0")
    my_message(peer, 0, hello)
    response = my_read(peer, 1)
    assert response[32:] == b"test\0\0db\0caching_sha2_password\0"
    if mode == "unsupported":
        return my_message(peer, 2, b"\xfeother\0")
    my_message(peer, 2, bytes(7))
    assert my_read(peer, 0) == b"\x16SELECT ?"
    if mode == "sequence":
        return my_message(peer, 5, b"\0")
    if mode == "truncated":
        return peer.sendall(b"\x04\0\0\x01\x01")
    column = bytes(6) + b"\x0c" + bytes(6) + b"\xfd" + bytes(5)
    eof = b"\xfe" + bytes(4)
    for i, packet in enumerate([struct.pack("<BIHHBH", 0, 42, 1, 1, 0, 0), column, eof, column, eof]):
        my_message(peer, i + 1, packet)
    data = b"oil' ? $1"
    assert my_read(peer, 0) == (struct.pack("<BIBI", 23, 42, 0, 1) +
                                b"\0\1\xfd\0" + bytes([len(data)]) + data)
    packets = [b"\1", column, eof, b"\0\0" + bytes([len(data)]) + data, eof]
    for seq, packet in enumerate(packets, 1):
        my_message(peer, seq, packet)
    assert my_read(peer, 0) == b"\x01"


def fixture(engine, mode, expected):
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, socket.socket(socket.AF_UNIX) as listener:
        path = tmp + "/fixture"
        listener.bind(path)
        listener.listen(1)
        listener.settimeout(10)
        statement = "SELECT $1" if engine == "pg" else "SELECT ?"
        proc = subprocess.Popen([*CLI, engine, path, "test", "db", statement, "oil' ? $1"],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            peer, _ = listener.accept()
            with peer:
                peer.settimeout(10)
                (pg_peer if engine == "pg" else my_peer)(peer, mode)
            output, _ = proc.communicate(timeout=10)
            if expected:
                assert proc.returncode and output.strip() == f"query failed {expected}".encode(), output
            else:
                assert proc.returncode == 0 and output == b"oil' ? $1", output
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()


@contextmanager
def postgres(bindir, tmp):
    data = tmp / "data"
    subprocess.run([bindir / "initdb", "-D", data, "--no-locale", "--encoding=UTF8",
                    "--auth-local=peer", "--auth-host=reject"], check=True,
                   timeout=60, stdout=subprocess.DEVNULL)
    ctl = [bindir / "pg_ctl", "-D", data, "-w"]
    subprocess.run([*ctl, "-o", f"-k {tmp} -c listen_addresses= -p 5432",
                    "-l", tmp / "pg.log", "start"], check=True, timeout=90)
    try:
        yield ["pg", str(tmp / ".s.PGSQL.5432"), USER, "postgres"]
    finally:
        subprocess.run([*ctl, "-m", "fast", "stop"], check=True, timeout=90)


@contextmanager
def mysql(base, tmp):
    assert re.fullmatch("[A-Za-z0-9_.-]+", USER) and USER != "root"
    log = tmp / "mysql.log"
    path = tmp / "mysql.sock"
    # This fixture expects the Oracle MySQL 8.4 Linux package layout.
    cmd = [base / "sbin/mysqld", "--no-defaults", f"--basedir={base}",
           f"--lc-messages-dir={base}/share/mysql-8.4", f"--plugin-dir={base}/lib/mysql/plugin",
           f"--datadir={tmp}/db", "--skip-networking", "--mysqlx=OFF", f"--socket={path}",
           f"--pid-file={tmp}/mysql.pid", "--secure-file-priv=NULL", "--local-infile=OFF",
           f"--log-error={log}"]
    subprocess.run([*cmd, "--initialize-insecure"], check=True, timeout=90)
    init = tmp / "init.sql"
    init.write_text("INSTALL PLUGIN auth_socket SONAME 'auth_socket.so';\n"
                    f"CREATE USER '{USER}'@'localhost' IDENTIFIED WITH auth_socket;\n"
                    "CREATE DATABASE oil_test;\n"
                    f"GRANT ALL ON oil_test.* TO '{USER}'@'localhost';\n")
    server = subprocess.Popen([*cmd, f"--init-file={init}"])
    try:
        deadline = time.monotonic() + 60
        while "ready for connections" not in log.read_text():
            if server.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError(log.read_text()[-1600:])
            time.sleep(0.05)
        yield ["mysql", str(path), USER, "oil_test"]
    finally:
        if server.poll() is None:
            server.terminate()
        server.wait(60)


def live(database, tmp):
    pg = database[0] == "pg"
    param = "$1" if pg else "?"
    select = "SELECT $1::text" if pg else "SELECT CAST(? AS CHAR)"

    def run(query, *args, expected=b"command\n"):
        result = subprocess.run([*CLI, *database, query, *args], timeout=15, capture_output=True)
        if expected is None:
            assert result.returncode and b"query failed" in result.stdout + result.stderr, result
        else:
            assert result.returncode == 0 and result.stdout == expected, result

    for message in ("", "Oil ✓", "z" * 250, "a" * 251, "a" * 4096):
        run(select, message, expected=message.encode())
    for integer in ("0", "42", "-19", "2147483647", "-2147483648", "-9223372036854775808"):
        run(f"SELECT {integer}", expected=integer.encode())
    if not pg:
        run("SELECT CAST(-1 AS UNSIGNED)", expected=b"18446744073709551615")
        run("CREATE TABLE oil_nums(a TINYINT, b SMALLINT UNSIGNED, c INT, d BIGINT)")
        run("INSERT INTO oil_nums VALUES (-128,65535,-2147483648,-9223372036854775808)")
        for column, expected in zip("abcd", (b"-128", b"65535", b"-2147483648", b"-9223372036854775808")):
            run(f"SELECT {column} FROM oil_nums", expected=expected)
        run("DROP TABLE oil_nums")
    run("SELECT NULL", expected=b"null\n")
    run("SELECT 'a' WHERE false", expected=b"no row\n")
    run("SELECT 'a' UNION ALL SELECT 'b'", expected=None)
    run("SELECT 'one', 'two'", expected=None)
    run("SELECT * FROM missing_oil_fixture", expected=None)
    run(select, expected=None)
    run("CREATE TABLE oil_notes(title varchar(256) PRIMARY KEY, body text)")
    title = "a/b' OR 1=1 --"
    run(f"INSERT INTO oil_notes VALUES ({param}, 'first')", title)
    run(f"UPDATE oil_notes SET body = 'second' WHERE title = {param}", title)
    run(f"SELECT body FROM oil_notes WHERE title = {param}", title, expected=b"second")
    run(f"SELECT body FROM oil_notes WHERE title = {param}", "' OR 1=1 --", expected=b"no row\n")
    for name, status in ((title, 200), ("missing", 404)):
        path = str(tmp / "lookup")
        proc = subprocess.Popen([*PREFIX, LOOKUP, path, *database], stdout=subprocess.PIPE)
        try:
            assert proc.stdout.readline() == b"ready\n"
            with socket.socket(socket.AF_UNIX) as stream:
                stream.settimeout(10)
                stream.connect(path)
                stream.sendall(f"GET /notes/{quote(name, safe='')} HTTP/1.1\r\nHost: local\r\n\r\n".encode())
                response = http.client.HTTPResponse(stream)
                response.begin()
                assert response.status == status, response.status
                assert response.read() == (b"second" if status == 200 else b"")
            assert proc.wait(10) == 0 and not os.path.exists(path)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    run(f"DELETE FROM oil_notes WHERE title = {param}", title)
    run("DROP TABLE oil_notes")
    print(database[0], "prepared statements and HTTP lookup passed")


for dialect in ("pg", "mysql"):
    fixture(dialect, "value", 0)
    fixture(dialect, "unsupported", 95)
    fixture(dialect, "truncated", 32)
fixture("mysql", "sequence", 71)
fixture("pg", "large", 90)
print("SQL protocol fixtures passed")
for var, engine in (("OIL_TEST_POSTGRES", postgres), ("OIL_TEST_MYSQL", mysql)):
    if os.environ.get(var):
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            with engine(Path(os.environ[var]).resolve(), Path(directory)) as connection:
                live(connection, Path(directory))
    else:
        print(f"{var} unset, live {engine.__name__} test skipped")
