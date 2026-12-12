"""Run inside an isolated directory on Apple silicon. Only trusted Oil compilers run."""
import hashlib
import json
import platform
import subprocess
import time
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def invoke(command, cwd):
    start = time.perf_counter_ns()
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, cwd=cwd,
                            env={}, check=True, timeout=60)
    elapsed = time.perf_counter_ns() - start
    if result.stdout or result.stderr:
        raise ValueError(f"unexpected compiler output on {command}")
    return elapsed


def verify(path):
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", path], check=True)


def main():
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("Run on native Apple silicon")
    plan = json.loads(Path("plan.json").read_bytes())
    for name, expected in plan["files"].items():
        if digest(Path(name)) != expected:
            raise ValueError(name)
    drivers = {}
    for name in plan["revisions"]:
        seed, driver = Path(name, "seed").resolve(), Path(name, "driver").resolve()
        verify(seed)
        invoke([seed, "build", "oil.oil", "-o", "driver"], seed.parent)
        verify(driver)
        for target, expected in plan["rebuilds"][name].items():
            invoke([driver, "build", "oil.oil", "-o", target, "--target", target], driver.parent)
            if digest(driver.parent / target) != expected:
                raise ValueError(f"{name}: failed to reproduce {target}")
        drivers[name] = driver
    raw = []
    for order in plan["rounds"]:
        row = {}
        for job, names in order:
            key, target = job.split("/")
            folder = Path("inputs", key)
            output = folder / "image"
            durations = {}
            for name in names:
                durations[name] = invoke([drivers[name], "build", *plan["arguments"][key],
                                          "-o", "image", "--target", target], folder)
                if digest(output) != plan["images"][job]:
                    raise ValueError(f"image drift on {name}, {job}")
                output.unlink()
            row[job] = durations
        raw.append(row)
    print(json.dumps({"schema": "oil.apple-build.v1", "system": platform.mac_ver()[0],
                      "machine": platform.machine(), "python": platform.python_version(),
                      "drivers": {name: digest(path) for name, path in drivers.items()},
                      "plan_sha256": digest(Path("plan.json")), "rounds_ns": raw}, indent=2))


if __name__ == "__main__":
    main()
