"""Exercise the current checkout without treating test fixtures as application defects."""
import collections
import json
import subprocess
import sys
from pathlib import Path


def verify(compiler, program, emulator, other, *project):
    commands = [[program]]
    if emulator:
        commands.append([emulator, other])
    # The same bytes reach both executables even when a source is changing.
    def compare(files, source, strict=False):
        flags = ["--strict"] if strict else []
        reports = []
        for command in commands:
            result = subprocess.run([*command, *flags, *files], input=source, capture_output=True, timeout=20)
            assert result.returncode in (0, 1) and not result.stderr, (files, result.stdout[:300])
            reports.append(result.stdout)
        assert reports[0] == reports[-1], files
        obj = json.loads(reports[0])
        assert obj["ok"] and obj["schema"] == "oil.lint.v1"
        assert obj["count"] == len(obj["diagnostics"]) and result.returncode == int(obj["count"] > 0)
        return obj

    core = [["oil.oil"], project, ["effects.oil"], ["divisors.oil"], ["smoke.oil"], ["bounds.oil"],
            ["result-fold.oil"], ["while.oil"], ["snapshots.oil"], ["models/fixed.oil", "models/counter.oil"]]
    for files in core:
        subprocess.run([compiler, "check", *files], check=True, timeout=15)
        report = compare(files, b"")
        assert not report["diagnostics"], (files, report["diagnostics"][:4])
        strict = compare(files, b"", True)
        assert [f["path"] for f in strict["files"]] == list(files)
    counters = collections.Counter()
    tested = 0
    root = Path(__file__).resolve().parents[3]
    for file in sorted(root.rglob("*.oil")):
        if file == root / "reference/prelude.oil":
            # This bridge declares hosted externs outside oindex's grammar.
            continue
        data = file.read_bytes()
        obj = compare([], data)
        assert obj["files"] == [{"path": None, "bytes": len(data), "start": 0}], file
        previous = -1
        for row in obj["diagnostics"]:
            pos = row["byte"]
            assert previous <= pos == row["combinedByte"] < row["endByte"] <= len(data), file
            assert row["line"] == data.count(b"\n", 0, pos) + 1, file
            assert row["column"] == pos - data.rfind(b"\n", 0, pos), file
            counters[row["code"]] += 1
            previous = pos
        tested += 1
    mode = "both CPU targets" if emulator else "the host"
    print(f"Checked {len(core)} compiled bundles and {tested} sources on {mode}")
    print("Single-file findings, including intentional fixtures", dict(counters))


if __name__ == "__main__":
    verify(*sys.argv[1:])
