"""Time complete synchronous pipe round trips. Run with verify.sh --bench."""

import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter_ns


SESSION, CONTEXT = sys.argv[1:]
TRIALS = 11
REPEATS = 4


def exchange(proc, line):
    if line:
        proc.stdin.write(line)
        proc.stdin.flush()
    return proc.stdout.readline()


def measure(files, selectors):
    digest = hashlib.sha256(b"".join(p.encode() + b"\0" + Path(p).read_bytes() + b"\0" for p in files)).hexdigest()
    command = [SESSION, *files]
    work = []
    for mode, selector in selectors:
        if isinstance(selector, tuple):
            args = ["--position", *map(str, selector)]
            query = dict(zip(("file", "line", "column"), selector))
        else:
            args = [selector]
            query = {"name": selector}
        request = json.dumps(dict(query, mode=mode, snapshot=digest), separators=(",", ":")).encode() + b"\n"
        work.append(([CONTEXT, "--" + mode, *args, *files], request))
    work *= REPEATS

    def fresh(session):
        elapsed = 0
        results = []
        for context, line in work:
            argv, data = (command, line) if session else (context, None)
            start = perf_counter_ns()
            with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                response = exchange(proc, data)
                elapsed += perf_counter_ns() - start
                proc.stdin.close()
                assert proc.stdout.read() == b"" and proc.wait() == 0
            results.append(response)
        return elapsed, results

    samples = []
    for trial in range(TRIALS + 1):
        one_shot, expected = fresh(False)
        cold, reference = fresh(True)
        start = perf_counter_ns()
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            info = exchange(proc, b'{"mode":"snapshot"}\n')
            first = perf_counter_ns() - start
            start = perf_counter_ns()
            replies = [exchange(proc, line) for _, line in work]
            warm = perf_counter_ns() - start
            proc.stdin.close()
            assert proc.stdout.read() == b"" and proc.wait() == 0
        metadata = json.loads(info)
        assert metadata["ok"] and metadata["snapshot"] == digest and replies == reference
        for actual, original in zip(replies, expected):
            doc, ref = json.loads(actual), json.loads(original)
            assert doc.pop("snapshot") == digest and doc.pop("schema") == "oil.session.v1" and doc["ok"]
            assert ref.pop("files") == files and ref.pop("schema") == "oil.context.v1" and ref == doc
        if trial:
            samples.append((one_shot, cold, first, warm, first + warm))

    totals = [round(median(column) / 1e6, 3) for column in zip(*samples)]
    print(json.dumps(dict(files=files, bytes=metadata["bytes"], declarations=metadata["total"],
                          trials=TRIALS, requests=len(work), replyBytes=sum(map(len, replies)),
                          medianMs=dict(zip(("oneShot", "cold", "startup", "warm", "startupAndWarm"), totals)))))


project = ["examples/project/" + name for name in ("vendor/stock/order.oil", "src/receipt.oil", "src/main.oil")]
measure(project, [("impact", "order"), ("deps", "main"), ("impact", (2, 4, 24)), ("deps", (1, 6, 16))])
compiler = Path("oil.oil").read_bytes()
lex_line = compiler[:compiler.index(b"fn lex(")].count(b"\n") + 1
measure(["oil.oil"], [("impact", "emit"), ("deps", "main"), ("impact", "lex"), ("deps", (0, lex_line, 4))])
