"""Deliberately break same-tick, empty-tick and short outputs."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import transit


class Divergence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = (transit.APP / "events/v1.bin").read_bytes()
        cls.expected = list(transit.checkpoints(cls.data))
        cls.rows = [row[-1] for row in cls.expected]

    def test_earliest_across_targets(self):
        # Earlier in replay order but later in driver order. Both edits
        # belong to the setup tick and can disappear in a tick-only log.
        def run_target(target, *args):
            rows = self.rows.copy()
            if target == "linux-x64":
                rows[22] = b"0\n"
            if target == "wasm-runtime":
                rows[1] = rows[16] = b"1\n"
            return {}, b"".join(rows)

        with tempfile.TemporaryDirectory() as tmp, patch.object(transit, "run_target", run_target):
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            report = transit.verify(root, out, None)
            saved = json.loads((out / "first-divergence.json").read_text())
            self.assertEqual(report["firstDivergence"], saved)
            self.assertEqual((saved["target"], saved["phase"], saved["tick"]),
                             ("wasm-runtime", "edit", 0))
            self.assertEqual(saved["event"]["id"], 2)
            self.assertEqual(saved["event"]["offset"], 32)
            self.assertEqual(bytes.fromhex(saved["event"]["hex"]), self.data[32:48])
            self.assertEqual(saved["expected"], self.rows[1].decode())
            self.assertEqual(saved["observed"], "1\n")

    def test_empty_tick_and_length(self):
        def difference(rows):
            return transit.first_difference(self.data, self.expected, b"".join(rows))

        rows = self.rows.copy()
        rows[30] = b"bad\n"
        diff = difference(rows)
        self.assertEqual((diff["tick"], diff["lastApplied"], diff["phase"]), (3, 27, "step"))
        self.assertIsNone(diff["event"])
        self.assertIsNone(difference(self.rows))
        self.assertIsNone(difference(self.rows[:-1])["observed"])
        self.assertEqual(difference(self.rows + [b"extra\n"])["phase"], "extra")


if __name__ == "__main__":
    unittest.main()
