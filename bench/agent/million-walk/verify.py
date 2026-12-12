"""Audit both saved runs without creating a tree or rerunning the walkers."""

import hashlib
import json
import statistics
from collections import Counter
from pathlib import Path


HERE = Path(__file__).resolve().parent


def expected():
    # Stream the expected byte order directly, independently of run.py.
    full, sparse = hashlib.sha256(), hashlib.sha256()
    for i in range(1000):
        prefix = b"./pkg%03d/" % i
        full.update(prefix + b"\0")
        for j in range(999):
            suffix = (b"rs", b"md", b"oil", b"txt")[(i + j) % 4]
            path = prefix + b"part%03d." % j + suffix + b"\0"
            full.update(path)
            if path.startswith(prefix + b"part000."):
                sparse.update(path)
    return {
        "all": dict(records=1_000_000, bytes=20_489_500, sorted_sha256=full.hexdigest()),
        "sparse": dict(records=1000, bytes=20_500, sorted_sha256=sparse.hexdigest()),
    }


def verify(name, oracle):
    report = json.loads((HERE / name).read_text())
    samples = report["samples"]
    assert report["oracle"] == oracle and len(samples) == 56
    assert report["directories"] == 1000 and report["files_per_directory"] == 999
    assert report["measured_pairs"] == 12 and report["warmup_pairs"] == 2
    for s in samples:
        assert s["status"] == s["stderr_bytes"] == 0
        assert s["maxrss_kib"] > 0 and 0 < s["first_ns"] <= s["total_ns"]
        assert s["pipe_bytes"] == 8192 or (name == "default-pipe.json" and s["pipe_bytes"] == 65536)
        assert all(s[k] == v for k, v in oracle[s["case"]].items())
    for case in oracle:
        for warmup, count in [(True, 2), (False, 12)]:
            rows = [s for s in samples if s["warmup"] == warmup and s["case"] == case]
            assert [s["round"] for s in rows] == [i // 2 + 1 for i in range(2 * count)]
            orders = Counter((a["tool"], b["tool"]) for a, b in zip(rows[::2], rows[1::2]))
            assert orders == {("ofd", "fd"): count // 2, ("fd", "ofd"): count // 2}
            if warmup:
                continue
            for tool in ("ofd", "fd"):
                for key in ("first_ns", "total_ns", "maxrss_kib"):
                    values = [s[key] for s in rows if s["tool"] == tool]
                    assert report["summary"][case][tool][key] == {
                        "min": min(values), "median": statistics.median(values), "max": max(values)}
    print(f"{name} passed all 56 output, order and measurement checks")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable Python assertions to verify results")
    oracle = expected()
    for filename in ("default-pipe.json", "raw.json"):
        verify(filename, oracle)
