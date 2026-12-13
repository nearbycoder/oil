"""Measure a checked Linux x64 Oil HTTP service against private SQL clusters."""
import argparse
import hashlib
import json
import os
import platform
import select
import selectors
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[3]
BOOT = ROOT / "bootstrap"
WEB = BOOT / "lib/web"
sys.path.insert(0, str(WEB / "tests"))
from sql import mysql, postgres
from verify import HTTP, LIBS, SERVER

BASE = "ef0ffef565c5caf1e4721be7c9e7a8ed456e52ea"
SEED = "seeds/oil-linux-x64"
CHECK = ["check", "--json", "--checked"]
BUILD = ["build", "--checked"]
TARGET = ["--target", "linux-x64"]
SQL = [WEB / (name + ".oil") for name in ("sql", "postgres", "mysql")]
NOTES = [*LIBS[:-1], *SERVER[:2], WEB / "pool.oil", *SQL,
         *(WEB / "async" / (name + ".oil") for name in ("pool", "http", "notes"))]
QUERY = [HTTP / "core.oil", *SQL, WEB / "examples/query.oil"]
# Clients, SQL connections, waiting jobs, requests per repetition.
CASES = {"single": (1, 1, 0, 256), "eight": (8, 8, 0, 512),
         "large": (8, 8, 0, 256), "mixed": (8, 8, 0, 256),
         "queued": (8, 2, 6, 64)}
WARMUP = 32
REPEATS = 6
BODIES = {"health": b"ok\n", "slow": b"delayed", "large": b"x" * 4096,
          **{f"key{i}": bytes([65 + i]) * 128 for i in range(8)}}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def reference(path):
    return subprocess.check_output(["git", "show", f"{BASE}:{path}"], cwd=ROOT)


def build(folder, name, files):
    compiler = folder / "oil"
    sources = []
    hashes = {}
    for i, path in enumerate(files):
        rel = path.relative_to(ROOT).as_posix()
        if name == "before":
            data = reference(rel)
        else:
            data = path.read_bytes()
        copy = folder / f"{name}-{i}.oil"
        copy.write_bytes(data)
        hashes[rel] = digest(data)
        sources.append(copy)
    check = json.loads(subprocess.check_output([compiler, *CHECK, *sources], timeout=90))
    assert check["ok"] and not check["diagnostics"], check
    image = folder / name
    subprocess.run([compiler, *BUILD, *sources, "-o", image, *TARGET], timeout=90, check=True)
    return {"sources": hashes, "check": check, "image": digest(image.read_bytes())}


def initialize(query, db):
    def command(sql):
        out = subprocess.check_output([query, *db, sql], timeout=10)
        assert out == b"command\n", (sql, out)

    command("CREATE TABLE items(title varchar(256) PRIMARY KEY, body text)")
    for key, body in BODIES.items():
        if key != "health":
            sql = "INSERT INTO items VALUES ('%s',%s)" % (key, "$1" if db[0] == "pg" else "?")
            out = subprocess.check_output([query, *db, sql, body], timeout=10)
            assert out == b"command\n"
    delay = "(SELECT body FROM pg_sleep(0.006))" if db[0] == "pg" else "IF(SLEEP(0.006)=0,body,NULL)"
    command("CREATE VIEW oil_notes AS SELECT title, CASE WHEN title='slow' THEN " +
            delay + " ELSE body END AS body FROM items")


def requests(case, n):
    result = []
    for index in range(n):
        key = f"key{index % 8}"
        if case == "large":
            key = "large"
        elif case == "queued" or (case == "mixed" and index % 16 == 0):
            key = "slow"
        elif case == "mixed" and index % 8 == 1:
            key = "health"
        path = "/health" if key == "health" else "/notes/" + key
        request = f"GET {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode()
        body = BODIES[key]
        expected = (b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " +
                    str(len(body)).encode() + b"\r\n\r\n" + body)
        result.append((request, expected))
    return result


def load(port, clients, jobs):
    # Issue one request per connection. Replace each finished client
    # immediately, without waiting on an earlier, slower response.
    latencies = [0] * len(jobs)
    with selectors.DefaultSelector() as poller:
        def launch(i):
            start = perf_counter_ns()
            sock = socket.socket()
            sock.settimeout(5)
            sock.connect(("127.0.0.1", port))
            sock.sendall(jobs[i][0])
            sock.setblocking(False)
            poller.register(sock, selectors.EVENT_READ, (i, start, bytearray()))

        try:
            begin = perf_counter_ns()
            for launched in range(clients):
                launch(launched)
            sent = clients
            while poller.get_map():
                ready = poller.select(5)
                assert ready, "service stalled"
                for entry, _ in ready:
                    sock = entry.fileobj
                    i, start, data = entry.data
                    part = sock.recv(16384)
                    if part:
                        data.extend(part)
                        continue
                    latencies[i] = perf_counter_ns() - start
                    assert data == jobs[i][1], (i, data[:120], jobs[i][1][:120])
                    poller.unregister(sock)
                    sock.close()
                    if sent < len(jobs):
                        launch(sent)
                        sent += 1
            elapsed = perf_counter_ns() - begin
        finally:
            for entry in list(poller.get_map().values()):
                entry.fileobj.close()
    return {"elapsedNs": elapsed, "latencyNs": latencies}


def measure(program, db, case):
    clients, slots, depth, count = CASES[case]
    args = [program, "0", str(count + WARMUP), "10000", str(slots), "5000", *db]
    if depth:
        args.append(str(depth))
    with subprocess.Popen(args, stdout=subprocess.PIPE) as child:
        try:
            assert select.select([child.stdout], [], [], 10)[0], "service start timed out"
            port = int(child.stdout.readline())
            load(port, clients, requests(case, WARMUP))
            result = load(port, clients, requests(case, count))
            assert child.wait(10) == 0 and child.stdout.read() == b""
            return result
        finally:
            if child.poll() is None:
                child.kill()


def collect(work, cpu):
    assert platform.machine() == "x86_64" and platform.system() == "Linux"
    os.sched_setaffinity(0, {cpu})
    sums = {path: sha for sha, path in (line.split() for line in reference("bootstrap/SHA256SUMS").decode().splitlines())}
    compiler = reference("bootstrap/" + SEED)
    sha = digest(compiler)
    assert sha == sums[SEED]
    (work / "oil").write_bytes(compiler)
    (work / "oil").chmod(0o700)
    model = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                 if line.startswith("model name"))
    record = {"schema": "oil.sql.http.v1", "baseline": BASE, "cpu": cpu, "model": model,
              "machine": platform.uname().machine, "kernel": platform.release(),
              "python": platform.python_version(), "seed": sha, "check": CHECK,
              "build": [*BUILD, "SOURCES", "-o", "NEW", *TARGET],
              "images": {name: build(work, name, QUERY if name == "query" else NOTES)
                         for name in ("before", "after", "query")},
              "warmup": WARMUP, "repeats": REPEATS, "cases": CASES, "servers": {}, "runs": []}
    record["workloads"] = {case: {"requests": digest(b"".join(x[0] for x in requests(case, n))),
                                  "responses": digest(b"".join(x[1] for x in requests(case, n)))}
                           for case, (_, _, _, n) in CASES.items()}
    for var, server, binary in (("OIL_TEST_POSTGRES", postgres, "postgres"),
                                ("OIL_TEST_MYSQL", mysql, "sbin/mysqld")):
        base = Path(os.environ[var]).resolve()
        version = subprocess.check_output([base / binary, "--version"], text=True).strip()
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp, server(base, Path(tmp)) as db:
            record["servers"][db[0]] = version.replace(str(base) + "/", "")
            initialize(work / "query", db)
            for case in CASES:
                print(db[0], case, flush=True)
                for trial in range(REPEATS):
                    order = ("before", "after") if trial % 2 == 0 else ("after", "before")
                    for image in order:
                        if case == "queued" and image == "before":
                            continue
                        stats = measure(work / image, db, case)
                        record["runs"].append({"db": db[0], "case": case, "trial": trial,
                                               "image": image, **stats})
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cpu", type=int, required=True)
    args = parser.parse_args()
    if not __debug__ or args.output.exists():
        parser.error("enable Python assertions and use a fresh output path")
    with tempfile.TemporaryDirectory() as tmp:
        result = collect(Path(tmp).resolve(), args.cpu)
    with args.output.open("x") as out:
        json.dump(result, out, separators=(",", ":"))
        out.write("\n")
