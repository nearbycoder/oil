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
    def compare(files, source, strict=False, fragment=False):
        flags = ["--strict"] if strict else []
        reports = []
        for command in commands:
            result = subprocess.run([*command, *flags, *files], input=source, capture_output=True, timeout=20)
            assert not result.stderr, (files, result.stderr[:300])
            reports.append((result.returncode, result.stdout))
        assert reports[0] == reports[-1], files
        status, output = reports[0]
        obj = json.loads(output)
        if fragment and status == 2:
            # A fragment can be part of an unfinished bundle or a parser fixture.
            # Require a structured reader error and byte parity even in this case.
            assert not obj["ok"] and obj["schema"] == "oil.index.v1" and obj["error"]["code"], obj
            return obj
        assert status in (0, 1), (files, output[:300])
        assert obj["ok"] and obj["schema"] == "oil.lint.v1"
        assert obj["count"] == len(obj["diagnostics"]) and result.returncode == int(obj["count"] > 0)
        return obj

    core = [["oil.oil"], project, ["effects.oil"], ["divisors.oil"], ["smoke.oil"], ["bounds.oil"],
            ["result-fold.oil"], ["while.oil"], ["snapshots.oil"], ["models/fixed.oil", "models/counter.oil"],
            ["tests/try/bindings.oil"], ["tests/services/plan.oil"], ["tests/ranges/timing.oil"],
            ["tests/narrow/widths.oil"], ["tests/signed-native/temperature.oil"], ["tests/signed-narrow/samples.oil"],
            ["tools/olint/examples/readings.oil"], ["../examples/variants.oil"]]
    for suite in ("generic-records", "generic-options", "match-guards", "option", "wildcards"):
        core.extend([str(path)] for path in sorted(Path("tests", suite, "pass").glob("*.oil")))
    core.extend([str(path)] for path in sorted(Path("tests/callbacks").glob("*.oil")))
    core.append([f"tests/private-functions/{name}.oil" for name in ("main", "right", "left")])
    core.append(["tests/generic-records/pass/imports/boxes.oil", "tests/generic-records/pass/imports/main.oil"])
    protocol = [f"tests/const/protocol/{name}.oil" for name in ("units", "frame", "checksum", "main")]
    core.extend([protocol, [protocol[-1], *protocol[:-1]]])
    for files in core:
        subprocess.run([compiler, "check", *files], check=True, timeout=15)
        report = compare(files, b"")
        assert not report["diagnostics"], (files, report["diagnostics"][:4])
        strict = compare(files, b"", True)
        assert [f["path"] for f in strict["files"]] == list(files)
    counters = collections.Counter()
    tested = 0
    rejected = collections.Counter()
    root = Path(__file__).resolve().parents[3]
    for file in sorted(root.rglob("*.oil")):
        try:
            data = file.read_bytes()
        except FileNotFoundError:
            continue  # A temporary source disappeared after discovery.
        obj = compare([], data, fragment=True)
        if not obj["ok"]:
            rejected[obj["error"]["code"]] += 1
            continue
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
    print("Single-file reader errors", dict(rejected))
    print("Single-file findings, including intentional fixtures", dict(counters))


if __name__ == "__main__":
    verify(*sys.argv[1:])
