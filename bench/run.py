"""Parity-gated Linux comparisons. Python 3.11+, external tools listed in README."""

import argparse
import hashlib
import io
import json
import os
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PINS = json.loads((HERE / "blood-linux-x86_64.json").read_text())
# name -> incumbent, Blood tool, common flags, redirected input.
CASES = {
    "count": ("rg", "bgrep", ["-F", "-c", "fn "], "source"),
    "dense": ("rg", "bgrep", ["-F", "-c", "fn "], "dense-source"),
    "numbered": ("rg", "bgrep", ["-F", "-n", "fn "], "source"),
    "allfiles": ("fd", "bfd", ["-j", "1", "-H", "-I", "-t", "f", "", "."], None),
    "find": ("fd", "bfd", ["-j", "1", "-H", "-I", "-t", "f", "-e", "rs", "", "."], None),
    "usage": ("du", "bdu", ["-skl", "."], None),
    "apparent": ("du", "bdu", ["-sbl", "."], None),
    "paths": ("jq", "bjq", ["-r", ".path"], "events"),
    "names": ("jq", "bjq", ["-r", ".user.name"], "events"),
    "tsv": ("awk", "bawk", ["-F\t", "{ s += $1 } END { print s }"], "tabular"),
    "sum": ("awk", "bawk", ["-F,", "{ s += $3 } END { print s }"], "csv"),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def install_blood(dest):
    for tool, pin in PINS.items():
        data = subprocess.check_output(
            ["curl", "-fsSL", "--max-time", "45", "--max-filesize", str(pin["size"]), pin["url"]]
        )
        if len(data) != pin["size"] or sha(data) != pin["sha256"]:
            raise RuntimeError(f"{tool} archive checksum mismatch")
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            member = tf.getmember(tool)
            if not member.isfile():
                raise RuntimeError(f"{tool} missing from release")
            (dest / tool).write_bytes(tf.extractfile(member).read())
        (dest / tool).chmod(0o755)


def allocated_blocks(tree):
    return tree.stat().st_blocks + sum(p.lstat().st_blocks for p in tree.rglob("*"))


def allocation_oracle(tree):
    # A filesystem can finish allocating or compressing a file after close.
    # Only use consecutive identical independent walks, never a tool's output.
    prior = allocated_blocks(tree)
    for _ in range(4):
        blocks = allocated_blocks(tree)
        if blocks == prior:
            return f"{(blocks + 1) // 2}\t.\n".encode()
        prior = blocks
    raise RuntimeError("fixture block allocation did not stabilize")


def fixtures(d):
    tree = d / "tree"
    tree.mkdir()
    names = []
    allfiles = []
    for i in range(128):
        folder = tree / f"pkg{i:03}"
        folder.mkdir()
        for j in range(128):
            ext = ("rs", "md", "oil", "txt")[(i + j) % 4]
            path = folder / f"part{j:03}.{ext}"
            path.write_bytes(b"x" * ((11 * j + i) % 128))
            allfiles.append(f"./{folder.name}/{path.name}\n")
            if ext == "rs":
                names.append(f"./{folder.name}/{path.name}\n")
    (d / "find.expected").write_text("".join(sorted(names)))
    (d / "allfiles.expected").write_text("".join(sorted(allfiles)))
    apparent = sum(f.lstat().st_size for f in tree.rglob("*") if not f.is_dir())
    (d / "apparent.expected").write_text(f"{apparent}\t.\n")
    for fixture, case, stride in [("source", "count", 17), ("dense-source", "dense", 2)]:
        with (d / fixture).open("wb") as f:
            for i in range(500_000):
                if i % stride == 0:
                    f.write(
                        f"pub fn record_{i}(x: usize) -> usize {{ x + 1 }} // fn alias\n".encode()
                    )
                else:
                    f.write(
                        f"    let offset_{i}: usize = size.saturating_sub(window.len());\n".encode()
                    )
        (d / f"{case}.expected").write_text(f"{len(range(0, 500_000, stride))}\n")
    with (d / "numbered.expected").open("w") as out:
        for i in range(0, 500_000, 17):
            out.write(f"{i + 1}:pub fn record_{i}(x: usize) -> usize {{ x + 1 }} // fn alias\n")
    with (
        (d / "events").open("w") as f,
        (d / "names.expected").open("w") as expected,
        (d / "paths.expected").open("w") as paths,
    ):
        for i in range(150_000):
            name = f"reader-{i % 4721:04}" if i % 97 else 'Café "West"'
            event = {
                "id": i,
                "user": {"id": i % 4721, "name": name},
                "status": (200, 200, 404)[i % 3],
                "path": f"/api/region/{i % 13}/records/{i}",
                "ms": i % 128,
                "agent": "oil-lab/1.0",
                "ok": i % 3 != 2,
            }
            print(json.dumps(event, separators=(",", ":")), file=f)
            print(name, file=expected)
            print(event["path"], file=paths)
    with (d / "csv").open("w") as f:
        total = 0
        for i in range(1_000_000):
            n = (i * 37) % 100
            f.write(f"item-{i},region-{i % 31},{n},ok\n")
            total += n
    (d / "sum.expected").write_text(f"{total}\n")
    with (d / "tabular").open("w") as f:
        for i in range(250_000):
            f.write(f"{i}\tkey-{i % 485}\topen\n")
    (d / "tsv.expected").write_text(f"{sum(range(250_000))}\n")
    (d / "usage.expected").write_bytes(allocation_oracle(tree))


def measure(rounds, blood, core, cli):
    # Inside the read-only mount namespace. The timer excludes bwrap and Python.
    os.sched_setaffinity(0, {core})
    rng = random.Random(42)
    results = {}
    for name, (ref, competitor, flags, data) in CASES.items():
        oil_args = {
            "bgrep": flags,
            "bfd": ["" if name == "allfiles" else ".rs"],
            "bdu": ["--bytes" if name == "apparent" else "--kib"],
            "bjq": ["path"] if name == "paths" else ["user", "name"],
            "bawk": ["\t", "1"] if name == "tsv" else [",", "3"],
        }[competitor]
        if cli:
            oil_args = flags
        program = "o" + competitor[1:]
        commands = {"oil": [f"/lab/{program}", *oil_args], ref: [f"/lab/{ref}", *flags]}
        if blood:
            extra = ["-j", "1"] if competitor == "bdu" else []
            commands[competitor] = [f"/lab/{competitor}", *extra, *flags]
        expected = Path(f"/lab/{name}.expected").read_bytes()
        input_path = f"/lab/{data}" if data else "/dev/null"
        metrics = {}
        for key, cmd in commands.items():
            with open(input_path, "rb") as f:
                got = subprocess.check_output(cmd, stdin=f, timeout=60)
            if competitor == "bfd":
                got = b"".join(sorted(got.splitlines(keepends=True)))
            if got != expected:
                raise RuntimeError(
                    f"{name}/{key} parity failed: {sha(got)} != {sha(expected)} "
                    f"({got[:50]!r} vs {expected[:50]!r})"
                )
            metrics[key] = {
                "command": cmd,
                "executable_bytes": Path(cmd[0]).stat().st_size,
                "executable_sha256": sha(Path(cmd[0]).read_bytes()),
                "samples": [],
            }
        order = list(commands)
        for i in range(rounds + 2):
            rng.shuffle(order)
            for key in order:
                with open(input_path, "rb") as f:
                    run = subprocess.run(
                        ["/lab/meter", *commands[key]],
                        stdin=f,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        check=True,
                        timeout=60,
                    )
                if i >= 2:
                    metrics[key]["samples"].append(list(map(float, run.stderr.split())))
        if name == "usage" and allocation_oracle(Path("/lab/tree")) != expected:
            raise RuntimeError("fixture block allocation changed during measurement")
        for result in metrics.values():
            result["median"] = list(map(statistics.median, zip(*result["samples"])))
        results[name] = {"sha256": sha(expected), "output_bytes": len(expected), "tools": metrics}
    print(json.dumps(results))


def benchmark(args):
    oil = ROOT / "target/release/oil"
    core = args.core if args.core is not None else min(os.sched_getaffinity(0))
    if args.cli:
        subprocess.run([ROOT / "scripts/tools.sh"], stdout=sys.stderr, check=True)
    meta = {
        "suite": "commands" if args.cli else "specialized",
        "platform": platform.platform(),
        "core": core,
        "cpu": next(
            line.split(": ", 1)[-1]
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        "runs": args.runs,
        "warmups": 2,
        "columns": ["wall_ms", "cpu_ms", "peak_rss_KiB"],
        "versions": {},
        "compiler_sha256": sha(oil.read_bytes()),
        "sources": {},
        "inputs": {},
        "files": 16384,
    }
    with tempfile.TemporaryDirectory(prefix="oil-lab-") as tmp:
        d = Path(tmp)
        shutil.copyfile(__file__, d / "run.py")
        shutil.copyfile(HERE / "blood-linux-x86_64.json", d / "blood-linux-x86_64.json")
        subprocess.run(["clang", "-O2", HERE / "meter.c", "-o", d / "meter"], check=True)
        for name, (ref, _, _, _) in CASES.items():
            program = "o" + CASES[name][1][1:]
            if (d / program).exists():
                continue
            if args.cli:
                inputs = sorted(
                    p for p in (ROOT / "tools" / program).iterdir() if p.suffix in {".oil", ".h"}
                )
                meta["sources"][program] = {p.name: sha(p.read_bytes()) for p in inputs}
                shutil.copy(ROOT / "out/bin" / program, d / program)
            else:
                source = HERE / f"programs/{program}.oil"
                meta["sources"][program] = sha(source.read_bytes())
                subprocess.run([oil, "build", source, "-o", d / program], check=True)
            path = shutil.which(ref)
            if not path:
                raise RuntimeError(f"{ref} is required")
            shutil.copy(path, d / ref)
        for tool in ["clang", "rustc", str(oil), *(case[0] for case in CASES.values())]:
            meta["versions"][Path(tool).name] = subprocess.check_output(
                [tool, "--version"], text=True
            ).splitlines()[0]
        for library in ["libpcre2-8", "libjq"] if args.cli else ["yyjson"]:
            meta["versions"][library] = subprocess.check_output(
                ["pkg-config", "--modversion", library], text=True
            ).strip()
        if args.fetch_blood:
            install_blood(d)
            meta["versions"].update({t: p["version"] for t, p in PINS.items()})
        fixtures(d)
        for file in ["source", "dense-source", "csv", "events", "tabular"]:
            data = (d / file).read_bytes()
            meta["inputs"][file] = {"bytes": len(data), "sha256": sha(data)}
        jail = [
            "bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--clearenv",
            "--setenv",
            "PATH",
            "/usr/bin",
            "--setenv",
            "LC_ALL",
            "C",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/bin",
            "/bin",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--ro-bind",
            tmp,
            "/lab",
            "--chdir",
            "/lab/tree",
        ]
        for lib in ("/lib", "/lib64"):
            if Path(lib).exists():
                jail += ["--ro-bind", lib, lib]
        out = subprocess.check_output(
            [
                *jail,
                "/usr/bin/python3",
                "-B",
                "/lab/run.py",
                "--inside",
                str(args.runs),
                str(int(args.fetch_blood)),
                str(core),
                str(int(args.cli)),
            ]
        )
        return {"environment": meta, "results": json.loads(out)}


if __name__ == "__main__":
    if sys.argv[1:2] == ["--inside"]:
        measure(*map(int, sys.argv[2:]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument(
            "--fetch-blood", action="store_true", help="fetch pinned, checksum-verified releases"
        )
        parser.add_argument(
            "--cli",
            action="store_true",
            help="build the general Oil commands and use exactly the native argument lists",
        )
        parser.add_argument("--runs", type=int, default=11)
        parser.add_argument("--core", type=int)
        options = parser.parse_args()
        if options.runs < 1:
            parser.error("runs must be positive")
        print(json.dumps(benchmark(options), indent=2))
