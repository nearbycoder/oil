"""Compare source encodings on pinned Linux x64 programs. See README.md."""
import argparse
from hashlib import sha256
import itertools
import json
import os
from pathlib import Path
import random
import re
from statistics import median
import string
import subprocess
import tempfile
import time

import tiktoken

ROOT = Path(__file__).resolve().parents[2]
PIN = "e3054759d8b0ba52b401adb38fde8b24b86e8359"
CASES = {
    "readings": ["tests/portable/readings.oil"],
    "telemetry": ["examples/telemetry/main.oil", "examples/telemetry/events.oil"],
    "odu": ["lib/time/calendar.oil", "tools/odu/inodes.oil", "tools/odu/zone.oil", "tools/odu/walk.oil"],
    "compiler": ["oil.oil"],
}
TOKEN = re.compile(r'//[^\n]*|"(?:\\.|[^"\\])*"|[A-Za-z_][A-Za-z_0-9]*|[0-9]+|\s+|\S')
MODES = ("original", "compact", "short", "opaque")
RUNS, WARMUP, SEED = 31, 2, 7107


def extract(path):
    return subprocess.check_output(["git", "-C", ROOT, "show", PIN + ":bootstrap/" + path])


def lex(source):
    return [t for t in TOKEN.findall(source) if not t.isspace() and not t.startswith("//")]


def rewrite(tokens, mapping):
    # This is a controlled experiment on four inputs, not a general formatter.
    chunks = []
    prev = ""
    for token in tokens:
        cur = mapping.get(token, token)
        if prev and ((prev[-1] in string.ascii_letters + string.digits + "_" and
                      cur[0] in string.ascii_letters + string.digits + "_") or
                     prev[-1] + cur[0] == "//"):
            chunks.append(" ")
        chunks.append(cur)
        prev = cur
    return "".join(chunks) + "\n"


def forms(files):
    words = {k: lex(source) for k, source in files.items()}
    tokens = list(itertools.chain.from_iterable(words.values()))
    used = set(tokens)
    names = sorted({tokens[i+1] for i, t in enumerate(tokens) if t == "fn"} - {"main"})
    candidates = ("z" + "".join(x) for n in range(1, 5)
                  for x in itertools.product(string.ascii_lowercase, repeat=n))
    short = dict(zip(names, (v for v in candidates if v not in used)))
    opaque = {k: "z" + sha256(k.encode()).hexdigest()[:12] for k in names}
    yield "original", files
    for mode, mapping in [("compact", {}), ("short", short), ("opaque", opaque)]:
        yield mode, {k: rewrite(stream, mapping) for k, stream in words.items()}


def measure(work, core):
    rng = random.Random(SEED)
    encodings = [tiktoken.get_encoding(x) for x in ("o200k_base", "cl100k_base")]
    compiler = work / "oil"
    compiler.write_bytes(extract("seeds/oil-linux-x64"))
    compiler.chmod(0o700)
    results = {}
    for name, sources in CASES.items():
        files = {Path(path).name: extract(path).decode() for path in sources}
        args = list(files)[:1] if name == "telemetry" else list(files)
        rows = results[name] = {}
        folders = {}
        expected = None
        for mode, bundle in forms(files):
            folder = folders[mode] = work / (name + "-" + mode)
            folder.mkdir()
            for filename, source in bundle.items():
                (folder / filename).write_text(source)
            report = json.loads(subprocess.check_output([compiler, "check", "--json", *args], cwd=folder))
            rows[mode] = {
                "bytes": sum(len(s.encode()) for s in bundle.values()),
                "files": {k: sha256(s.encode()).hexdigest() for k, s in bundle.items()},
                "tokens": {e.name: sum(len(e.encode_ordinary(s)) for s in bundle.values()) for e in encodings},
                "oil_tokens": report["tokens"],
                "samples_ns": [],
            }
        for n in range(WARMUP + RUNS):
            order = list(MODES)
            rng.shuffle(order)
            for mode in order:
                folder = folders[mode]
                command = [compiler, "build", *args, "-o", "image"]
                start = time.perf_counter_ns()
                subprocess.run(command, cwd=folder, check=True, stdout=subprocess.DEVNULL)
                elapsed = time.perf_counter_ns() - start
                file = folder / "image"
                image = file.read_bytes()
                file.unlink()
                if expected is None:
                    expected = image
                if image != expected or rows[mode]["oil_tokens"] != rows["original"]["oil_tokens"]:
                    raise ValueError(f"{name}/{mode} changed code or Oil tokens")
                rows[mode]["image_sha256"] = sha256(image).hexdigest()
                if n >= WARMUP:
                    rows[mode]["samples_ns"].append(elapsed)
        for row in rows.values():
            row["median_ms"] = median(row["samples_ns"]) / 1e6
    return {"revision": PIN, "compiler_sha256": sha256(compiler.read_bytes()).hexdigest(),
            "host": os.uname().machine, "core": core, "tokenizer": tiktoken.__version__,
            "runs": RUNS, "warmup": WARMUP, "seed": SEED, "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, default=min(os.sched_getaffinity(0)))
    args = parser.parse_args()
    os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(measure(Path(tmp), args.core), indent=2))
