"""Run the array-updates-next experiment with new pins, CPU and shuffles."""

from contextlib import contextmanager
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

previous = import_module("bench.agent.array-updates-next.run")
HERE = Path(__file__).resolve().parent
REVISION = "3225f800b900f8427dd841cc2e76d352293bb70a"
CANDIDATE = "3789db68fc8b86ae3cf3f71f35d6cab17647b1ca529ccb74c5b11269eb3fe266"
MAIN = (64, 73566)
REPEAT = (32, 73567)
CPU = 11


@contextmanager
def settings():
    # The earlier CLI reads these constants at call time. Scope overrides to
    # one invocation so the two archives can also be checked in one process.
    with patch.object(previous.prior, "CPU", CPU), patch.multiple(
        previous, REVISION=REVISION, HERE=HERE, PATCH=HERE / "candidate.patch",
        CANDIDATE=CANDIDATE, MAIN=MAIN, REPEAT=REPEAT,
    ):
        yield previous


if __name__ == "__main__":
    with settings() as study:
        study.main()
