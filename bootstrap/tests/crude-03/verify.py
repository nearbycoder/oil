#!/usr/bin/env python3
"""APP-6. Compare unchanged Crude offline and replay OTRP on all six drivers."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
ROOT = BOOT.parent
CRUDE = "860a1c642f2572e2612486e943a921f7d059d0f7"
RELEASE = "7f8c078f3cdfca4fc3184e1ba5fbecab2998840d"
RELEASE_SEED = "fd403784d217ab00fcf4ed60a5c6856694eb61b95d876a1178a4286945b2bc0e"
GALLERY_TRACE = "a4851317078a10c3402e8969789d2a52177a144fee3c8b0266ed862d34dd576d"
SEED = BOOT / "seeds/oil-linux-x64"
STANDALONE = ("console", "list", "slider")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*args, cwd=ROOT, env=None, timeout=180):
    return subprocess.run(args, cwd=cwd, env=env, timeout=timeout, check=True,
                          stdout=subprocess.PIPE).stdout


def candidate(work):
    run("sha256sum", "--check", "SHA256SUMS", cwd=BOOT)
    seeds = {}
    for target in ("linux-x64", "linux-arm64"):
        path = work / target
        run(SEED, "build", BOOT / "oil.oil", "-o", path, "--target", target)
        if sha(path) != sha(BOOT / "seeds" / ("oil-" + target)):
            raise ValueError("refresh the candidate seed for " + target)
        seeds[target] = sha(path)
    return dict(revision=run("git", "rev-parse", "HEAD").decode().strip(),
                compilerSourceSha256=sha(BOOT / "oil.oil"), seeds=seeds,
                manifestSha256=sha(BOOT / "SHA256SUMS"))


def build_pages(crude, oil, directory, arm):
    # Invoke the pinned builder with an explicit scratch directory. This
    # retains the exact four native drivers that generated reference.json.
    env = dict(os.environ, OIL_HOME=str(oil), OIL=str(oil / "bootstrap/seeds/oil-linux-x64"))
    directory.mkdir()
    pages = directory.with_name(directory.name + "-pages")
    print("Building", pages.name, file=sys.stderr, flush=True)
    output = run(sys.executable, "-IB", "-c",
                 'import runpy, sys; from pathlib import Path; '
                 'runpy.run_path("tools/pages.py")["pages"](*map(Path, sys.argv[1:]))',
                 pages, directory, cwd=crude, env=env, timeout=600)
    if arm:
        run("tools/build-gallery.sh", directory / "arm-gallery", "linux-arm64", cwd=crude, env=env)
        for name in STANDALONE:
            run("tools/build-hd.sh", name, directory / ("arm-" + name), "linux-arm64",
                cwd=crude, env=env)
    artifacts = {p.name: sha(p) for p in sorted(directory.iterdir()) if os.access(p, os.X_OK)}
    modules = {p.name: sha(p) for p in sorted((pages / "modules").glob("*.wasm"))}
    return dict(artifacts=artifacts, catalogSha256=sha(pages / "catalog.json"),
                modulesSha256=hashlib.sha256(json.dumps(modules, sort_keys=True).encode()).hexdigest(),
                pagesCheck=output.decode().strip())


def gallery(work, out, args):
    crude, locked = work / "crude", work / "locked"
    crude.mkdir()
    if run("git", "rev-parse", "refs/tags/v0.2.0^{commit}").decode().strip() != RELEASE:
        raise ValueError("expected Oil v0.2.0")
    archive = run("git", "-C", args.crude, "archive", "--format=tar", CRUDE)
    subprocess.run(["tar", "-xf", "-", "-C", crude], input=archive, check=True)
    if (crude / "oil.lock").read_text().strip() != RELEASE:
        raise ValueError("wrong Crude lock")
    run("tools/oil-snapshot.sh", locked, cwd=crude, env=dict(os.environ, OIL_HOME=str(ROOT)))
    if sha(locked / "bootstrap/seeds/oil-linux-x64") != RELEASE_SEED:
        raise ValueError("expected v0.2.0 Linux x64 release hash")
    old, new = work / "release", work / "candidate"
    with ThreadPoolExecutor(max_workers=2) as pool:
        before = pool.submit(build_pages, crude, locked, old, False)
        after = pool.submit(build_pages, crude, ROOT, new, True)
        release, product = before.result(), after.result()
    old_pages, new_pages = work / "release-pages", work / "candidate-pages"
    catalog = json.loads((old_pages / "catalog.json").read_bytes())
    names = [entry["name"] for entry in catalog]
    scenes = (crude / "examples/scenes.txt").read_text().split()
    replays = {p.stem for p in (crude / "tests").glob("*.replay")}
    tours = sum(len(entry["tours"]) for entry in catalog)
    if (replays != set(scenes) or len(scenes) != 77 or len(names) != 80 or tours != 200
            or set(names) != replays.union(STANDALONE)):
        raise ValueError("incomplete Crude catalog")
    sizes = {entry["name"]: entry["width"] * entry["height"] for entry in catalog}
    result = dict(crude=CRUDE, oilLock=RELEASE, releaseSeedSha256=RELEASE_SEED,
                  release=release, candidate=product, registered=len(scenes), standalone=list(STANDALONE),
                  walkthroughs=tours, nativeFlags={
                      "gallery": "build SOURCES -o NEW --target linux-x64",
                      "standalone": "build SOURCES -o NEW",
                      "candidateArm64": "build SOURCES -o NEW --target linux-arm64"},
                  wasmFlags=["--runtime", "SOURCES", "-o", "NEW"], browser=None)

    def compare(name):
        return run("node", HERE / "gallery.mjs", old, new, name, timeout=600)

    # Merge in catalog order regardless of worker scheduling.
    print("Comparing individual gallery inputs", file=sys.stderr, flush=True)
    log = out / "gallery.jsonl"
    with ThreadPoolExecutor(max_workers=args.jobs) as pool, log.open("xb") as dest:
        for data in pool.map(compare, names):
            dest.write(data)
    rows = [json.loads(line) for line in log.read_bytes().splitlines()]
    inputs = sum(bool(row["step"]) for row in rows)
    if (len(rows), inputs) != (1480, 1200) or sha(log) != GALLERY_TRACE:
        raise ValueError("changed Crude inputs or release output, inspect gallery.jsonl")
    result.update(inputs=inputs, checkpoints=len(rows), pixels=sum(sizes[r["name"]] for r in rows),
                  logicalFrames=sum("logicalRgb" in r for r in rows), checkpointsSha256=sha(log))
    if args.browser:
        result["browser"] = {}
        for label, pages in [("release", old_pages), ("candidate", new_pages)]:
            print("Checking Chromium", label, file=sys.stderr, flush=True)
            result["browser"][label] = run("node", "tests/pages-browser.mjs", pages,
                                          cwd=crude, timeout=600).decode().splitlines()
        if os.getenv("CHROMIUM"):
            result["browser"]["version"] = run(os.environ["CHROMIUM"], "--version").decode().strip()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new evidence directory")
    parser.add_argument("--crude", type=Path, default=os.getenv("CRUDE_ROOT"))
    parser.add_argument("--jobs", type=int, default=4, help="concurrent gallery workers")
    parser.add_argument("--browser", action="store_true", help="also run Crude's offline Playwright test")
    parser.add_argument("--transit-only", action="store_true")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("run on Linux x64")
    if not args.transit_only and not args.crude:
        parser.error("provide --crude or CRUDE_ROOT")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if args.browser and args.transit_only:
        parser.error("--browser requires the gallery")
    if args.crude:
        args.crude = args.crude.resolve()
        for path in [args.output.resolve(), Path(tempfile.gettempdir()).resolve()]:
            if path == args.crude or args.crude in path.parents:
                parser.error("keep output and TMPDIR outside Crude")
    os.environ.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    versions = {}
    for key, default in (("QEMU_AARCH64", "qemu-aarch64"), ("WINE", "wine")):
        tool = shutil.which(os.getenv(key) or default)
        if not tool:
            parser.error("set " + key + " for full execution")
        os.environ[key] = os.path.abspath(tool)
        versions[key] = run(tool, "--version").decode().splitlines()[0]
    versions["node"] = run("node", "--version").decode().strip()
    args.output.mkdir()
    out = args.output.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        report = dict(schema="oil.crude-03.v1", candidate=candidate(work), hosts=versions)
        sys.path.insert(0, str(HERE))
        import transit
        report["transit"] = transit.verify(work, out, SEED)
        ok = report["transit"]["firstDivergence"] is None
        if ok and not args.transit_only:
            report["gallery"] = gallery(work, out, args)
        report["ok"] = ok
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        if not ok:
            raise SystemExit("Transit mismatch. See " + str(out / "first-divergence.json"))
        print(out / "report.json")


if __name__ == "__main__":
    main()
