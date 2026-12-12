"""Offline differential tests. Pass module names to select a subset."""
import sys
import tempfile
from pathlib import Path

from verify import check_program, position_cases

CORE = ["codec", "validate"]
RANGES = ["unicode/classify", "ranges"]

TESTS = {
    "lines": (CORE + RANGES + ["utf16", "positions", "lines"], position_cases),
}


def main():
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        for name in sys.argv[1:] or TESTS:
            libraries, fixtures = TESTS[name]
            check_program(folder, name, libraries + ["tests/assertions"], fixtures(folder))


if __name__ == "__main__":
    main()
