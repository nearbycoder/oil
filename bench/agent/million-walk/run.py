"""Compare freestanding ofd and fd on one private, disk-backed Linux tree."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path


HERE = Path(__file__).resolve().parent
SEED = Path("bootstrap/seeds/oil-linux-x64")
SOURCES = [
    "bootstrap/lib/time/calendar.oil", "bootstrap/lib/time/arithmetic.oil",
    "bootstrap/lib/time/parse.oil", "bootstrap/lib/utf8/codec.oil",
    "bootstrap/lib/utf8/unicode/fold_data.oil", "bootstrap/lib/utf8/unicode/classify.oil",
    "bootstrap/tools/ofd/options.oil", "bootstrap/tools/ofd/filter.oil",
    "bootstrap/tools/ofd/walk.oil", "bootstrap/tools/ofd/main.oil",
]
FLAGS = ["-j", "1", "-H", "-I", "-0", "--show-errors"]
CASES = {
    "all": [*FLAGS, "", "."],
    "sparse": [*FLAGS, "-t", "f", "-F", "part000.", "."],
}
ENV = {"LC_ALL": "C"}
TOOLS = ("ofd", "fd")
WARMUPS = 2
ROUNDS = 12


def digest(data):
    return hashlib.sha256(data).hexdigest()


def listing(paths):
    data = b"\0".join(paths) + b"\0"
    return dict(records=len(paths), bytes=len(data), sorted_sha256=digest(data))


def query(*args):
    return subprocess.check_output(args, text=True, timeout=10).strip()


def preflight(directory, entries):
    fs = query("stat", "-f", "-c", "%T", directory)
    st = os.statvfs(directory)
    space = st.f_bavail * st.f_frsize
    # Btrfs allocates inodes from metadata space and reports zero inode slots.
    dynamic = fs == "btrfs" and st.f_files == 0
    if fs in ("tmpfs", "ramfs") or space < 8 * 2**30:
        raise ValueError("need disk-backed scratch with at least 8 GiB available")
    if not dynamic and st.f_favail < entries + 100_000:
        raise ValueError("insufficient free inodes for the tree and reserve")
    return dict(filesystem=fs, available_bytes=space,
                available_inodes=None if dynamic else st.f_favail, dynamic_inodes=dynamic)


def build(work):
    seed_hash = digest(SEED.read_bytes())
    if f"{seed_hash}  seeds/{SEED.name}" not in Path("bootstrap/SHA256SUMS").read_text().splitlines():
        raise ValueError("Linux x64 seed digest mismatch")
    fd = shutil.which("fd")
    if not fd:
        raise ValueError("fd required on PATH")
    exes = {"ofd": work / "ofd", "fd": Path(fd).resolve()}
    check = json.loads(query(SEED, "check", "--json", "--all", "--strict-borrows", *SOURCES))
    if not check["ok"]:
        raise ValueError(check)
    subprocess.run([SEED, "build", *SOURCES, "-o", exes["ofd"], "--target", "linux-x64"],
                   check=True, timeout=30)
    subprocess.run(["cc", "-O2", "-std=c11", "-Wall", "-Wextra", "-Werror",
                    HERE / "meter.c", "-o", work / "meter"], check=True, timeout=30,
                   env={**os.environ, "TMPDIR": str(work)})
    info = dict(seed=str(SEED), seed_sha256=seed_hash, sources=SOURCES,
                sources_sha256=digest(b"\n".join(Path(s).read_bytes() for s in SOURCES)),
                check=check, cc=query("cc", "--version").splitlines()[0],
                harness_sha256={s: digest((HERE / s).read_bytes()) for s in ("run.py", "meter.c")},
                binaries={tool: dict(version=query(path, "--version"), bytes=path.stat().st_size,
                                     sha256=digest(path.read_bytes())) for tool, path in exes.items()})
    return exes, info


def generate(root, packages, deadline):
    root.mkdir()
    # Construct the oracle from the fixture recipe, without walking the tree.
    expected = {"all": [], "sparse": []}
    for i in range(packages):
        if time.monotonic() >= deadline:
            raise TimeoutError("tree generation exceeded the run budget")
        folder = root / f"pkg{i:03}"
        folder.mkdir()
        prefix = f"./{folder.name}/".encode()
        expected["all"].append(prefix)
        directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for j in range(999):
                ext = ("rs", "md", "oil", "txt")[(i + j) % 4]
                name = f"part{j:03}.{ext}".encode()
                os.close(os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=directory))
                path = prefix + name
                expected["all"].append(path)
                if j == 0:
                    expected["sparse"].append(path)
        finally:
            os.close(directory)
    return expected


def measure(work, exe, case, expected):
    p = subprocess.run([work / "meter", exe, *CASES[case]], cwd=work / "tree", env=ENV,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    if p.returncode or p.stderr:
        raise ValueError(exe, case, p.returncode, p.stderr[:500])
    header, _, data = p.stdout.partition(b"\n")
    first, total, rss, pipe, status = map(int, header.split())
    if status or not 0 < first <= total or rss <= 0 or pipe <= 0:
        raise ValueError("invalid measurement", header)
    paths = data.split(b"\0")
    if paths.pop() or len(paths) != len(expected):
        raise ValueError(exe, case, "incomplete listing")
    first_path = paths[0].decode()
    paths.sort()
    if paths != expected:
        raise ValueError(exe, case, "listing differs from generated paths")
    return dict(first_ns=first, total_ns=total, maxrss_kib=rss, pipe_bytes=pipe,
                first_path=first_path, status=status, stderr_bytes=len(p.stderr),
                stdout_sha256=digest(data), **listing(paths))


def summarize(samples):
    summary = {}
    for case in CASES:
        summary[case] = {}
        for tool in TOOLS:
            trials = [s for s in samples if s["case"] == case and s["tool"] == tool
                      and not s["warmup"]]
            stats = {}
            for key in ("first_ns", "total_ns", "maxrss_kib"):
                values = [s[key] for s in trials]
                stats[key] = dict(min=min(values), median=statistics.median(values), max=max(values))
            summary[case][tool] = stats
    return summary


def run(args, work):
    deadline = time.monotonic() + 300
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    packages, rounds = (4, 2) if args.smoke else (1000, ROUNDS)
    storage = preflight(work, 1000 * packages)
    exes, build_info = build(work)
    host = dict(kernel=platform.release(), arch=platform.machine(), python=platform.python_version(),
                cpu=args.cpu, model=next(line.split(":", 1)[1].strip() for line in
                                        Path("/proc/cpuinfo").read_text().splitlines()
                                        if line.startswith("model name")), **storage)
    revision = query("git", "rev-parse", "HEAD")
    print(f"Creating {packages * 1000:,} entries on {storage['filesystem']}", file=sys.stderr)
    expected = generate(work / "tree", packages, deadline)
    oracle = {case: listing(paths) for case, paths in expected.items()}
    samples = []
    for i in range(WARMUPS + rounds):
        # Flip tool order each round and case order every two measured rounds.
        warmup = i < WARMUPS
        number = i if warmup else i - WARMUPS
        print("Warmup" if warmup else "Round", number + 1, file=sys.stderr)
        for case in (reversed(CASES) if number % 4 >= 2 else CASES):
            for tool in (reversed(TOOLS) if number % 2 else TOOLS):
                if time.monotonic() >= deadline:
                    raise TimeoutError("trial budget exhausted")
                result = measure(work, exes[tool], case, expected[case])
                samples.append(dict(warmup=warmup, round=number + 1, case=case, tool=tool, **result))
    return dict(started=started, revision=revision, host=host, build=build_info, environment=ENV, arguments=CASES,
                directories=packages, files_per_directory=999, oracle=oracle, warmup_pairs=WARMUPS,
                measured_pairs=rounds, summary=summarize(samples), samples=samples)


def terminate(signum, frame):
    raise SystemExit(128 + signum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", required=True, type=int)
    parser.add_argument("--scratch", required=True, type=Path, help="existing disk-backed directory")
    parser.add_argument("--smoke", action="store_true", help="4,000 entries and two measured pairs")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("requires native Linux x64")
    if args.cpu not in os.sched_getaffinity(0):
        parser.error("CPU unavailable")
    os.sched_setaffinity(0, {args.cpu})
    signal.signal(signal.SIGTERM, terminate)
    with tempfile.TemporaryDirectory(prefix="million-walk-", dir=args.scratch.resolve()) as tmp:
        report = run(args, Path(tmp))
    json.dump(report, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
