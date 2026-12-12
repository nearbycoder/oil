"""Exercise the repository's ojq contracts on the just-built freestanding image."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "bench"))
from fixtures import prepare

ENV = dict(os.environ, LC_ALL="C", TZ="UTC", HOME="/nonexistent", NO_COLOR="1")


def invoke(command, case):
    with tempfile.TemporaryDirectory(prefix="ojq-case-") as scratch:
        prepare(Path(scratch), case)
        result = subprocess.run(
            [*command, *case["args"]], cwd=scratch, env=ENV,
            input=case["stdin"].encode(), capture_output=True, timeout=15,
        )
        assert result.returncode == case["status"], (
            case["name"], command, result.returncode, result.stderr[:300]
        )
        return result.stdout


def verify(binary, runner):
    count = 0
    for group in ("ojq-filters", "ojq-options", "ojq-edge"):
        cases = json.loads((ROOT / "tests/cases" / f"{group}.json").read_text())
        for case in cases:
            expected = invoke(["jq"], case)
            got = invoke([*runner, binary], case)
            assert got == expected, (case["name"], got[:300], expected[:300])
            count += 1
    print(f"{binary.name}: {count} repository fixtures match jq stdout and exit status")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() / f"ojq-{sys.argv[2]}", sys.argv[3:])
