"""Verify the archived pairs or replay both Linux targets."""

from contextlib import contextmanager
from importlib import import_module
from unittest.mock import patch

from . import run

previous = import_module("bench.agent.array-updates-next.check")
MANIFEST = "a206e724167293b60e22554cb4c8281b2b8297cf582d4e6bc99fe3558aad7b50"


@contextmanager
def settings():
    # Keep the original analysis, order checks, intervals and table format.
    with run.settings(), patch.object(previous, "MANIFEST", MANIFEST):
        yield previous


if __name__ == "__main__":
    with settings() as verification:
        verification.main()
