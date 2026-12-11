"""Tests for the freestanding command conformance runner."""

import json
import tempfile
import unittest
from pathlib import Path

from bench import standalone_parity as parity
from bench.standalone_parity import Capture, Case


def case(**values):
    return Case("ogrep-files", {"name": "search", "args": [], "status": 0, **values})


class Selection(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "ogrep-files.json"
        self.path.write_text(json.dumps([case(name="Zulu").spec, case(name="Alpha").spec]))
        (self.root / "oawk-records.json").write_text(json.dumps([case().spec]))

    def test_order_filters_and_exclusions(self):
        all_cases, groups = parity.select(suite=self.root)
        self.assertEqual([c.spec["name"] for c in all_cases], ["search", "Zulu", "Alpha"])
        subset, meta = parity.select(["ogrep"], "aLPHa", self.root)
        self.assertEqual(subset, all_cases[2:])
        self.assertEqual(meta["oawk-records"]["selected"], 0)
        self.assertEqual(meta["ogrep-files"]["available"], 2)
        self.assertEqual(meta["ogrep-files"]["selected"], 1)
        self.assertEqual(groups["ogrep-files"]["cases_sha256"], parity.sha(self.path.read_bytes()))
        for only, pattern in [(["unknown"], ""), (["ogrep"] * 2, ""), ([], "missing")]:
            with self.assertRaises(ValueError):
                parity.select(only, pattern, self.root)

    def test_malformed_fixtures_never_disappear(self):
        for bad in [case().spec, case(args=[3]).spec, case(status=True).spec, case(sort="no").spec]:
            self.path.write_text(json.dumps([bad, case().spec]))
            with self.assertRaises(ValueError):
                parity.select(["oawk"], suite=self.root)


class ExactResults(unittest.TestCase):
    def test_sorting_is_opt_in_and_preserves_multiplicity_and_final_record(self):
        for order, delim in [("lines", b"\n"), ("nul", b"\0")]:
            a = Capture(0, delim.join([b"a", b"b", b"a", b""]))
            b = Capture(0, delim.join([b"a", b"a", b"b", b""]))
            self.assertEqual(parity.compare(case(), a, b)["result"], "different")
            self.assertEqual(parity.compare(case(sort=order), a, b)["result"], "match")
            for invalid in (b.stdout[:-1], b.stdout[2:], b.stdout + delim):
                row = parity.compare(case(sort=order), a, Capture(0, invalid))
                self.assertEqual(row["result"], "different")

    def test_stderr_does_not_mask_or_invent_a_match(self):
        ref = Capture(2, b"partial", b"diagnostic")
        actual = Capture(2, b"partial", b"other")
        self.assertEqual(parity.compare(case(status=2), ref, actual)["result"], "match")
        for bad in (Capture(1, b"partial"), Capture(2, b"partial\n")):
            self.assertEqual(parity.compare(case(status=2), ref, bad)["result"], "different")

    def test_signal_timeout_and_invalid_reference_never_pass(self):
        for invalid in (Capture(-9), Capture(None, error="timeout")):
            self.assertEqual(parity.compare(case(), invalid, None)["result"], "skipped")
            self.assertEqual(parity.compare(case(), Capture(0), invalid)["result"], "error")
        self.assertEqual(parity.compare(case(), Capture(1), None)["result"], "skipped")


if __name__ == "__main__":
    unittest.main()
