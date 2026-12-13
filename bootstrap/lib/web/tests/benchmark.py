"""Measure local checked Oil programs. Preserve the batch times in a new JSON file."""
import argparse
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
from server import bulk, client, cmd, loopback, read_http, receive, request, serve
from sql import mysql, postgres
from verify import BOOT, HERE, HOST, HTTP, LIBS, ROOT, SERVER, build


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sample_http(program):
    # Separate connections. Validate the whole response inside each timed batch.
    with loopback(program, 1 + 11 * 128) as address:
        data = bytes(range(256))
        with socket.create_connection(address, 5) as peer:
            peer.sendall(request("PUT", "/cache/x", data))
            read_http(peer, b"", 204)
        payload = request("GET", "/cache/x")
        samples = []
        for _ in range(11):
            start = perf_counter_ns()
            for _ in range(128):
                with socket.create_connection(address, 5) as peer:
                    peer.sendall(payload)
                    read_http(peer, data)
            samples.append(perf_counter_ns() - start)
        return samples[1:]


def sample_resp(program):
    data = bytes(range(256))
    with serve(program, "resp", 1) as path, client(path) as peer:
        peer.sendall(cmd(b"SET", b"x", data))
        receive(peer, b"+OK\r\n")
        payload, expected = cmd(b"GET", b"x") * 16, bulk(data) * 16
        samples = []
        for _ in range(11):
            start = perf_counter_ns()
            for _ in range(64):
                peer.sendall(payload)
                receive(peer, expected)
            samples.append(perf_counter_ns() - start)
        return samples[1:]


def sample_sql(program, connection):
    samples = {"fresh": [], "reuse": []}
    for i in range(11):
        order = ("fresh", "reuse") if i % 2 else ("reuse", "fresh")
        for mode in order:
            result = subprocess.run([*program, *connection, mode], check=True, timeout=45, capture_output=True)
            assert not result.stderr and int(result.stdout) > 0, result
            if i:
                samples[mode].append(int(result.stdout))
    return samples


def measure(folder):
    sources = {
        "http": [*LIBS, *SERVER[:2], ROOT / "pool.oil", ROOT / "examples/loopback.oil"],
        "resp": [*LIBS, *SERVER, ROOT / "examples/server.oil"],
        "sql": [HTTP / "core.oil", ROOT / "sql.oil", ROOT / "postgres.oil", ROOT / "mysql.oil",
                HERE / "repeat.oil"],
    }
    programs = {key: build(folder, key, files)[HOST] for key, files in sources.items()}
    report = {
        "schema": "oil.web.local.v1", "machine": platform.machine(), "kernel": platform.release(),
        "affinity": sorted(os.sched_getaffinity(0)), "python": platform.python_version(),
        "seed": digest(BOOT / "seeds" / f"oil-linux-{HOST}"), "flags": ["--checked"],
        "images": {key: digest(prog[-1]) for key, prog in programs.items()},
        "samples": {}, "engines": {},
    }

    def record(name, batch, samples):
        assert len(samples) == 10 and min(samples) > 0
        us = round(median(samples) / batch / 1000, 3)
        report["samples"][name] = {"operations": batch, "batchNs": samples, "medianUsPerOp": us}
        print(f"{name}  {us} us per operation (median batch)")

    record("http-get", 128, sample_http(programs["http"]))
    record("resp-get-pipeline-16", 1024, sample_resp(programs["resp"]))
    for var, engine, executable in (("OIL_TEST_POSTGRES", postgres, "postgres"),
                                    ("OIL_TEST_MYSQL", mysql, "sbin/mysqld")):
        if not os.environ.get(var):
            print(f"{var} unset, skipping {engine.__name__}")
            continue
        base = Path(os.environ[var]).resolve()
        version = subprocess.check_output([base / executable, "--version"], text=True)
        report["engines"][engine.__name__] = version.strip().replace(str(base), "ENGINE")
        with tempfile.TemporaryDirectory(dir="/tmp") as directory, engine(base, Path(directory)) as connection:
            for mode, samples in sample_sql(programs["sql"], connection).items():
                record(f"{engine.__name__}-{mode}", 64, samples)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if not __debug__ or args.output.exists():
        parser.error("enable Python assertions and use a new report path")
    with tempfile.TemporaryDirectory() as tmp:
        report = measure(Path(tmp))
    with args.output.open("x") as file:
        json.dump(report, file, indent=2)
        file.write("\n")
