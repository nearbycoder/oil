"""The disk benchmark must never learn its expected result from a participant."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import run


class AllocationTests(unittest.TestCase):
    def test_delayed_allocation(self):
        with patch.object(run, "allocated_blocks", side_effect=[130056, 130048, 130048]):
            self.assertEqual(run.allocation_oracle(None), b"65024\t.\n")

    def test_unstable_allocation_fails_closed(self):
        with patch.object(run, "allocated_blocks", side_effect=[2, 3, 2, 3, 2]):
            with self.assertRaisesRegex(RuntimeError, "did not stabilize"):
                run.allocation_oracle(None)

    def test_counts_directories_and_rounds_up_once(self):
        with tempfile.TemporaryDirectory() as folder:
            tree = Path(folder)
            sub = tree / "sub"
            sub.mkdir()
            file = sub / "example"
            file.write_bytes(b"abc")
            expected = sum(path.stat().st_blocks for path in (tree, sub, file))
            self.assertEqual(run.allocated_blocks(tree), expected)
        with patch.object(run, "allocated_blocks", return_value=7):
            self.assertEqual(run.allocation_oracle(None), b"4\t.\n")


if __name__ == "__main__":
    unittest.main()
