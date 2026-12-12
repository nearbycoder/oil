"""Count Linux write syscalls for the five map probes in separate untimed builds."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from . import check, run


def measure(work, saved):
    cases, metadata = run.prepare(work)
    if any(saved[key] != value for key, value in metadata.items()):
        raise ValueError("unexpected sources or compilers")
    results = {}
    for name in run.PROBES:
        root = work / run.BASE / "bootstrap" if name in run.APPS else work / name
        key = f"{name}/{run.HOST}"
        case = cases[name]
        results[key] = {}
        for mode in ("plain", "mapped"):
            if mode == "mapped":
                case = run.Mapped(name, case.files, case.stdout)
            command = [work / run.BASE / run.SEED, *case.arguments(run.HOST)]
            with subprocess.Popen(command, cwd=root, env={}, stdin=subprocess.DEVNULL) as proc:
                # Leave the exited child waitable until we have read its counters.
                os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)
                raw = Path(f"/proc/{proc.pid}/io").read_text()
                if proc.wait() != 0:
                    raise ValueError(f"{key}/{mode}: build failed")
            counters = {k: int(v) for k, v in (line.split(": ") for line in raw.splitlines())}
            outputs = {"image": saved["outputs"][key]}
            if mode == "mapped":
                outputs["image.map"] = saved["maps"][key]
            for path, expected in outputs.items():
                data = (root / path).read_bytes()
                if run.identity(data)["sha256"] != expected["sha256"]:
                    raise ValueError(f"{key}/{mode}: {path} changed")
                (root / path).unlink()
            if counters["wchar"] != sum(out["bytes"] for out in outputs.values()):
                raise ValueError(f"{key}/{mode}: unexpected write volume")
            results[key][mode] = {k: counters[k] for k in ("syscw", "wchar")}
    return results


if __name__ == "__main__":
    report = json.loads(check.SAVED.read_bytes())
    with tempfile.TemporaryDirectory(prefix="oil-writes-") as tmp:
        print(json.dumps(measure(Path(tmp), report), indent=2))
