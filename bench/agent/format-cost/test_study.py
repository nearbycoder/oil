"""Offline integrity, compaction and pairing checks."""

from copy import deepcopy
from importlib.util import find_spec
import json
from statistics import median
import unittest

from . import check, study


class SourceTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("tiktoken"), "source_cost imports tiktoken")
    def test_compact_preserves_boundaries_and_literals(self):
        source = (b'// header\r\nlet p: Box<u64> = f("a // b \\""); // end\n'
                  b'let x: option<u64>=none; let n = a / / b;')
        expected = b'let p:Box<u64> =f("a // b \\"");let x:option<u64>=none;let n=a/ /b;\n'
        self.assertEqual(study.compact(source), expected)
        self.assertEqual(study.compact(expected), expected)
        self.assertNotEqual(study.code(source), study.code(expected.replace(b"> =", b">=")))

    def test_location_in_import(self):
        root = b"use boxes;\n"
        files = {"main.oil": root, "boxes.oil": b"// old name\n  x.missing"}
        at, pos = study.location(files, 16)
        self.assertEqual(at, dict(file="boxes.oil", index=2, token="missing"))
        self.assertEqual(pos, dict(byte=16, combinedByte=len(root) + 17, line=2, column=5))
        with self.assertRaises(ValueError):
            study.location(files, 17)

    def test_encode_each_file_separately(self):
        class Encoder:
            name = "test"

            def encode_ordinary(self, s):
                return s.split()

        metrics = study.metadata({"a": b"ab", "b": b"cd"}, [Encoder()])
        self.assertEqual(metrics["test"], 2)
        self.assertEqual(metrics["bytes"], 4)


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(check.SAVED.read_text())

    def test_published_tables(self):
        stats = check.analyze(self.report)
        self.assertEqual(len(stats["timings"]), 60)
        self.assertEqual(stats["totals"]["compact"]["o200k_base"], 117629)
        self.assertEqual(check.markdown(self.report, stats), check.SAVED.with_name("results.md").read_text())

    def test_pairs_use_order_and_exclude_warmups(self):
        series = check.validate(self.report)
        before, after = [], []
        for rows in self.report["rounds_ns"][2:]:
            row, = [r for r in rows if r[0] == "compiler/linux-x64"]
            before.append(row[2 + row[1].index("o")])
            after.append(row[2 + row[1].index("c")])
        self.assertEqual(series["compiler/linux-x64"]["original"], before)
        self.assertEqual(series["compiler/linux-x64"]["compact"], after)
        results = check.paired(before, after)
        changes = sorted(100 * (a - b) / b for a, b in zip(after, before, strict=True))
        self.assertEqual(results["interval_95_pct"], [changes[22], changes[38]])
        self.assertEqual(results["median_pct"], median(changes))

    def test_rejects_incomplete_schedule(self):
        for change in (
            lambda r: r.pop(),
            lambda r: r[0].pop(),
            lambda r: r[1][0].pop(),
            lambda r: r[2].reverse(),
        ):
            data = deepcopy(self.report)
            change(data["rounds_ns"])
            with self.assertRaises(ValueError):
                check.validate(data)

    def test_rejects_invalid_samples_and_layouts(self):
        for index, field, value in ((0, 2, 0), (3, 2, True), (4, 2, -1), (5, 1, "oooo")):
            data = deepcopy(self.report)
            data["rounds_ns"][index][0][field] = value
            with self.assertRaises(ValueError):
                check.validate(data)

    def test_rejects_tampered_evidence(self):
        for keys in (
            ("revision",),
            ("environment", "affinity"),
            ("evidence", "cases", "signed", "images", "linux-arm64", "sha256"),
            ("evidence", "cases", "interleave", "sources", "compact", "cl100k_base"),
            ("evidence", "rejected", "import", "at", "index"),
            ("evidence", "rejected", "strict", "layouts", "compact", "byte"),
        ):
            data = deepcopy(self.report)
            dest = data
            for key in keys[:-1]:
                dest = dest[key]
            dest[keys[-1]] = None
            with self.assertRaises(ValueError):
                check.validate(data)
