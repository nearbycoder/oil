#!/usr/bin/env python3
"""Measure a pinned omac on Apple silicon or audit an existing run offline."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import tempfile
import time

SCHEMA = "oil.mac.measure.v1"
VARIANTS = {"window": [], "menu-crude": ["--menu-bar", "--crude"]}
BUNDLE = ["--release", "--checked", "--json"]
PROFILE = ["--press", "2", "--seconds", "2", "--json"]
STAGES = ("sdk", "test", "check", "compile", "resources", "host", "link", "sign", "totalBuild")
SAMPLES = 15
PROFILES = 3


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(*args, env=None):
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          env=env, check=True, timeout=180).stdout


def order(i):
    return list(VARIANTS)[::(-1 if i % 2 else 1)]


def inputs(driver, project, variant):
    run(driver, "new", project, "--template", "mac-app", *VARIANTS[variant])
    pins = {}
    for target, flags in [("Oil", []), ("App", ["--appkit"])]:
        lock = (project / (target + ".lock")).read_bytes()
        check(lock == run(driver, "lock", project, *flags), "stale starter lock")
        for line in lock.decode().splitlines():
            digest, name = line.split("  ", 1)
            check(sha((project / name).read_bytes()) == digest, "source/lock mismatch")
        pins[target + ".lock"] = sha(lock)
    return pins


def collect(driver, revision, work):
    check(platform.system() == "Darwin" and platform.machine() == "arm64", "use native Apple silicon")
    run("/usr/bin/codesign", "--verify", "--strict", driver)
    report = dict(schema=SCHEMA, target="macos-arm64", revision=revision,
                  driverSha256=sha(driver.read_bytes()), machine=run("/usr/sbin/sysctl", "-n",
                  "machdep.cpu.brand_string").decode().strip(), system=platform.mac_ver()[0],
                  bundleFlags=BUNDLE, profileFlags=PROFILE, projects={}, rows=[])
    # Doctor warms the installed tools. Its cache is separate from every
    # measured project, including the first SDK and icon lookup.
    config = json.loads(run(driver, "doctor", "--json",
                            env=dict(os.environ, OMAC_CACHE_DIR=str(work / "doctor"))))
    report["sdk"] = {k: config["sdk"][k] for k in ("version", "build", "xcode")}
    report["clang"] = run(config["sdk"]["clang"], "--version").decode().splitlines()[0]
    report["python"] = config["python"]
    for variant in VARIANTS:
        project = work / variant / "Focus"
        project.parent.mkdir()
        report["projects"][variant] = dict(flags=VARIANTS[variant], locks=inputs(driver, project, variant))

    def sample(variant, kind, number):
        settings = report["projects"][variant]
        folder = work / variant
        project = folder / "Focus"
        output = folder / (kind + str(number)) / "Focus.app"
        output.parent.mkdir()
        env = dict(os.environ, OMAC_CACHE_DIR=str(folder / "cache"))
        flags = PROFILE if kind == "profile" else BUNDLE
        args = [driver, "profile" if kind == "profile" else "bundle", project,
                *flags, "-o", output]
        if kind == "image":
            args.append("--dmg")
        start = time.perf_counter_ns()
        data = run(*args, env=env)
        duration = (time.perf_counter_ns() - start) / 1e6
        build = json.loads(data)
        check(build["schema"] == "oil.mac.app.v1" and build["ok"] and build["release"]
              and build["flags"] == ["--checked"] and build["signing"] == "adhoc"
              and build["target"] == report["target"] and not build["updates"]
              and build["driverSha256"] == report["driverSha256"], "unexpected build options")
        check(build["tests"]["ok"] and build["tests"]["passed"] == 3 and
              build["tests"]["failed"] == 0 and build["locks"] == settings["locks"], "failed core")
        run("/usr/bin/codesign", "--verify", "--strict", "--deep", output)
        exe = output / "Contents/MacOS/Focus"
        check(build["executableSha256"] == sha(exe.read_bytes()), "signed executable mismatch")
        row = dict(variant=variant, kind=kind, index=number, wallMs=round(duration, 3))
        for k in ("objectSha256", "executableSha256", "executableBytes", "milliseconds", "cache"):
            row[k] = build[k]
        if kind == "profile":
            row["profile"] = build["profile"]
        if kind == "image":
            image = output.with_suffix(".dmg")
            check(build["diskImageSha256"] == sha(image.read_bytes()), "disk image mismatch")
            row["diskImageSha256"] = build["diskImageSha256"]
        report["rows"].append(row)

    for kind, index, variant in schedule():
        sample(variant, kind, index)
    report["medians"] = medians(report)
    return report


def schedule():
    for i in range(SAMPLES + 1):
        for name in order(i):
            yield "first" if i == 0 else "repeat", i, name
    for i in range(PROFILES):
        for name in order(i):
            yield "profile", i, name
    for name in VARIANTS:
        yield "image", 0, name


def medians(report):
    def median(rows, *path):
        values = rows
        for field in path:
            values = [v[field] for v in values]
        return round(statistics.median(values), 3)

    result = {}
    for variant in VARIANTS:
        rows = [r for r in report["rows"] if r["variant"] == variant]
        warm = [r for r in rows if r["kind"] == "repeat"]
        profiles = [r["profile"] for r in rows if r["kind"] == "profile"]
        stage = {s: median(warm, "milliseconds", s) for s in STAGES}
        # Compute each paired sum before taking the median.
        stage["compileAndLink"] = median([sum(r["milliseconds"][s] for s in ("compile", "link"))
                                          for r in warm])
        result[variant] = dict(wallMs=median(warm, "wallMs"), stagesMs=stage,
                               launchToDisplayMs=median(profiles, "launchToDisplayMs"))
        for phase in ("initial", "second"):
            result[variant][phase] = {key: median(profiles, phase, key) for key in profiles[0][phase]}
    return result


def verify(report):
    check((report["schema"], report["target"]) == (SCHEMA, "macos-arm64"), "wrong report")
    check(re.fullmatch("[a-f0-9]{40}", report["revision"]), "expected the full Oil revision")
    check(re.fullmatch("[a-f0-9]{64}", report["driverSha256"]), "bad compiler pin")
    check(report["bundleFlags"] == BUNDLE and report["profileFlags"] == PROFILE, "changed options")
    check(set(report["projects"]) == set(VARIANTS), "missing project")
    pins = {}
    for variant, flags in VARIANTS.items():
        project = report["projects"][variant]
        check(project["flags"] == flags, "changed starter")
        check(set(project["locks"]) == {"Oil.lock", "App.lock"}, "missing lock")
        for name, value in project["locks"].items():
            check(re.fullmatch("[a-f0-9]{64}", value), "bad lock")
            pins.setdefault(name, set()).add(value)
    check(len(pins["Oil.lock"]) == 1 and len(pins["App.lock"]) == 2, "unexpected project split")
    rows = report["rows"]
    check([(r["kind"], r["index"], r["variant"]) for r in rows] == list(schedule()), "wrong schedule")
    objects = {}
    for row in rows:
        first = row["kind"] == "first"
        profile = row["kind"] == "profile"
        expected = dict(host=not first and not (profile and row["index"] == 0), icon=not first, sdk=not first)
        check(row["cache"] == expected, "unexpected cache state")
        name = row["variant"]
        check(objects.setdefault(name, row["objectSha256"]) == row["objectSha256"], "object drift")
        for k in ("objectSha256", "executableSha256"):
            check(re.fullmatch("[a-f0-9]{64}", row[k]), "bad output pin")
        check(row["executableBytes"] > 0, "empty app")
        times = row["milliseconds"]
        stages = set(STAGES)
        if row["kind"] == "image":
            stages.add("diskImage")
            check(re.fullmatch("[a-f0-9]{64}", row["diskImageSha256"]), "bad disk image")
        check(set(times) == stages and all(math.isfinite(t) and t > 0 for t in times.values()), "bad stage")
        check(math.isfinite(row["wallMs"]) and row["wallMs"] >= times["totalBuild"]
              and sum(times.values()) <= 2 * times["totalBuild"] + 0.01, "inconsistent build time")
        if profile:
            sample = row["profile"]
            crude = int("--crude" in VARIANTS[name])
            check(sample["button"] == 2 and sample["launchToDisplayMs"] > 0, "unexpected activation")
            check(sample["launchFrames"] == sample["launchBitmaps"] == crude, "startup bitmap mismatch")
            for phase in ("initial", "second"):
                p = sample[phase]
                check(p["wallMs"] >= 1900 and p["cpuMs"] >= 0 and
                      math.isclose(p["cpuPercent"], 100 * p["cpuMs"] / p["wallMs"]), "bad CPU sample")
                check(p["peakResidentBytes"] >= p["residentBytes"] > 0 and p["physicalFootprintBytes"] > 0,
                      "bad memory sample")
                check(p["bitmapAllocations"] == 0, "bitmap not reused")
                check((p["timerEvents"] > 0) == (phase == "second"), "unexpected timer activity")
                check((p["framesCopied"] > 0) == (phase == "second" and crude == 1), "wrong rendering")
    check(len(set(objects.values())) == len(VARIANTS), "identical GUI objects")
    check(report["medians"] == medians(report), "inconsistent medians")


def rebuild(report, checkout, work):
    # Works offline on both Linux host architectures and Apple silicon.
    build = checkout / "bootstrap/tools/omac/build.sh"
    driver = work / "omac"
    run(build, driver)
    check(sha(driver.read_bytes()) == report["driverSha256"], "different driver, use the recorded sources")
    if platform.system() == "Linux":
        driver = work / "omac-cross"
        run(build, "--cross", driver)
    for variant in VARIANTS:
        project = work / variant
        check(inputs(driver, project, variant) == report["projects"][variant]["locks"], "different sources")
        obj = work / (variant + ".o")
        run(driver, "object", project, "--appkit", "--checked", "-o", obj)
        digest = sha(obj.read_bytes())
        check(all(row["objectSha256"] == digest for row in report["rows"] if row["variant"] == variant),
              "different checked object")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(required=True, dest="command")
    writer = cmds.add_parser("collect")
    writer.add_argument("path", type=Path)
    writer.add_argument("--driver", type=Path, required=True)
    writer.add_argument("--revision", required=True)
    reader = cmds.add_parser("verify")
    reader.add_argument("path", type=Path)
    reader.add_argument("--rebuild", type=Path, metavar="OIL_CHECKOUT")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder).resolve()
        if args.command == "collect":
            check(not os.path.lexists(args.path), "use a fresh destination")
            data = collect(args.driver.resolve(strict=True), args.revision, work)
            verify(data)
            with args.path.open("x") as out:
                json.dump(data, out, indent=2, sort_keys=True, allow_nan=False)
                out.write("\n")
        else:
            data = json.loads(args.path.read_bytes())
            verify(data)
            if args.rebuild:
                rebuild(data, args.rebuild.resolve(strict=True), work)
    print(f"Verified {len(data['rows'])} Apple silicon builds and {2 * PROFILES} profiles")


if __name__ == "__main__":
    main()
