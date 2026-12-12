"""Audit saved samples and recompute paired statistics without creating any files."""

import hashlib
import json
from pathlib import Path

from . import run


def fixture():
    paths = {"all": [], "sparse": []}
    for package in range(run.PACKAGES):
        folder = b"./pkg%03d/" % package
        paths["all"].append(folder)
        for part in range(999):
            ext = (b"rs", b"md", b"oil", b"txt")[(package + part) % 4]
            name = folder + b"part%03d." % part + ext
            paths["all"].append(name)
            if part == 0:
                paths["sparse"].append(name)
    return paths


def verify(report):
    assert (report["directories"], report["files_per_directory"]) == (run.PACKAGES, 999)
    assert (report["warmups"], report["rounds"]) == (run.WARMUPS, run.ROUNDS)
    assert report["arguments"] == run.CASES and report["environment"] == run.walk.ENV
    build = report["build"]
    assert build["parent"] == run.BASE and build["check"]["ok"] and build["parent_check"]["ok"]
    assert build["harness_sha256"]["ofd-latency/run.py"] == run.walk.digest(Path(run.__file__).read_bytes())
    paths = fixture()
    for case, names in paths.items():
        data = b"".join(name + b"\0" for name in names)
        assert report["oracle"][case] == dict(records=len(names), bytes=len(data),
                                               sorted_sha256=hashlib.sha256(data).hexdigest())
    samples, arm = report["samples"], report["arm64"]
    assert [(r["case"], r["tool"]) for r in arm] == [
        (case, tool) for case in run.CASES for tool in run.TOOLS if tool != "fd"]
    for r in samples:
        assert r["pipe_bytes"] == 8192 and r["status"] == r["stderr_bytes"] == 0
        assert 0 < r["first_ns"] <= r["total_ns"] and r["maxrss_kib"] > 0
    for r in samples + arm:
        case, tool = r["case"], r["tool"]
        expected = report["oracle"][case]
        assert all(r[key] == value for key, value in expected.items())
        assert r["first_path"].encode() in paths[case]
        if r["stdout_sha256"] == expected["sorted_sha256"]:
            assert r["first_path"].encode() == paths[case][0]
        if tool != "fd":
            sorted_output = case == "sparse" and tool != "stream"
            assert r["stdout_sha256"] == (expected["sorted_sha256"] if sorted_output
                                          else report["discovery_sha256"][case])
    assert report["summary"] == run.summarize(samples)
    print(f"Verified {len(samples)} timed samples, {len(arm)} ARM64 replays and paired summaries")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable Python assertions to verify results")
    verify(json.loads(Path(__file__).with_name("raw.json").read_bytes()))
