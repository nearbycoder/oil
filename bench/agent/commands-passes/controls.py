"""Run the six original stream comparisons absent from the nine-command study."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from . import replay

lab = replay.lab
base_protocol = replay.protocol
CASES = {name: cmd for name, cmd in lab.suite.CASES.items() if name not in lab.CASES}


@contextmanager
def stream_protocol(pins, revision, rounds):
    # The base protocol verifies both eleven-task archives, including
    # every command line, output digest, image, and input manifest.
    with base_protocol(pins, revision, rounds) as plan:
        original = replay.study.read(lab.HERE.parent / "commands-current")[0]
        inputs = dict(original["environment"]["inputs"], tree=plan["inputs"]["tree"])
        tasks = {}
        for name, command in CASES.items():
            row = original["results"][name]
            tasks[name] = dict(commands=lab.commands(*command), stdin=command[3],
                               stdout=dict(bytes=row["output_bytes"], sha256=row["sha256"]))
        path = Path(__file__)
        harness = dict(plan["harness"])
        harness[str(path.relative_to(lab.suite.ROOT))] = lab.suite.sha(path.read_bytes())
        streams = dict(plan, cases=tasks, inputs=inputs, harness=harness)
        with patch.object(lab, "CASES", CASES), patch.object(lab, "protocol", return_value=streams):
            yield streams


if __name__ == "__main__":
    with patch.multiple(replay, protocol=stream_protocol, FOCUS=tuple(CASES)):
        replay.main()
