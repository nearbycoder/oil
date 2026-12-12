"""Recheck the nine command workloads using the first strict builds of all five tools."""

import argparse
from contextlib import contextmanager
from importlib import import_module
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

study = import_module("bench.agent.commands-options.verify")
lab = study.collect
HERE = Path(__file__).resolve().parent
REVISION = "eb9798d1e051b93a63f6a2807c4ace2cd078ebdb"
SEED = {"bytes": 313625, "sha256": "fd403784d217ab00fcf4ed60a5c6856694eb61b95d876a1178a4286945b2bc0e"}
BUILD = {
    "revision": REVISION,
    "target": "linux-x64",
    "manifest_sha256": "d2280b49eed871a34cf81c763ccac65950da4ab379a7afa23c437f1722742526",
    "seed": SEED,
    "oil.oil": {"bytes": 442150, "sha256": "a9a5431f901af665145fd3002b82e4c46d6facfbc0632dbeae1505fa40d9e91b"},
    "stage1_and_rebuild": SEED,
}
SOURCES = {
    "tools/ogrep/regex.oil": "0e1feb784a20281eeb26250631efb375c483fb922fc72128f1300192fe370a0d",
    "tools/ogrep/entry.oil": "1808ca9fd838c955db0e50dcbbee8fc26d873a7db865507e51ddc5df56573c39",
    "tools/odu/walk.oil": "48a94cb967afc2d78989a81a55d4d27be53fdf7dda7fb90a94ea8ed02082bf67",
}
IMAGES = {
    "ogrep": {"bytes": 271315, "sha256": "f5d04f9e30e2609e02402266837ed28db0897e6fe36e9a708f46f953d15d01bf"},
    "odu": {"bytes": 83227, "sha256": "40a1201abea0a6dbf2a13d66975b89f4994c6ca16ed198f6f9de34f53a358cba"},
}
STRICT = ["--must-use", "--strict-borrows"]


@contextmanager
def checked_builds():
    # Keep the archived collector and its recorded hash intact. Change only
    # the Oil pins, then compare every staged command to a fresh strict build.
    original_plan = lab.protocol
    original_build = lab.build

    def plan():
        result = original_plan()
        for files in result["sources"].values():
            for entry in files:
                if entry[0] in SOURCES:
                    entry[1] = SOURCES[entry[0]]
        result["images"].update(IMAGES)
        result["strict"] = STRICT
        result["harness"]["bench/agent/commands-checked/replay.py"] = lab.suite.sha(Path(__file__).read_bytes())
        return result

    def build(work, directory, protocol):
        original_build(work, directory, protocol)
        compiler = work / "rebuilt"
        for name, files in protocol["sources"].items():
            sources = [path for path, _ in files]
            strict = work / (name + "-strict")
            for args in (["check", "--json", "--all", *STRICT, *sources],
                         ["build", *STRICT, *sources, "-o", strict]):
                output = subprocess.check_output([compiler, *args], env={}, cwd=work / "bootstrap", timeout=60)
                if args[0] == "check":
                    report = json.loads(output)
                    if not report["ok"] or report["diagnostics"]:
                        raise ValueError(f"{name} failed strict checks")
            if strict.read_bytes() != (directory / name).read_bytes():
                raise ValueError(f"{name} differs under strict flags")

    with patch.multiple(lab, BUILD=BUILD, REVISION=REVISION, protocol=plan, build=build):
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=HERE)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", type=Path, metavar="BLOOD_DIR")
    mode.add_argument("--collect", type=Path, metavar="BLOOD_DIR")
    args = parser.parse_args()
    with checked_builds():
        if args.collect:
            for i, seed in enumerate(lab.SEEDS, 1):
                record = lab.collect(args.collect, seed)
                with (args.directory / f"run-{i}.json").open("x") as out:
                    print(json.dumps(record, separators=(",", ":"), allow_nan=False), file=out)
        records = study.read(args.directory)
        table = "\n".join(study.markdown(records))
        if args.replay:
            replay = lab.collect(args.replay)
            for key in ("plan", "affinity", "preflight", "postflight"):
                lab.expect(replay[key], records[0][key], f"replay {key}")
        print(table)


if __name__ == "__main__":
    main()
