"""Check the pinned study without executing a compiler or starting a timing run."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import check, run


class Study(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(check.SAVED.read_bytes(), object_pairs_hook=check.compare.unique_keys)

    def test_saved_comparisons(self):
        rows = check.analyze(self.data)
        self.assertEqual(len(rows), 64)
        total = [r for name, r in rows.items() if name.startswith("total/")]
        self.assertEqual(len(total), 34)
        self.assertEqual(sum(r["losses"] for r in total), 2017)
        self.assertEqual(sum(r["status"] == "regression" for r in total), 9)
        self.assertTrue(all(r["interval_95_pct"][0] > 0 for r in total))
        self.assertTrue(all(min(r["median_pct_by_first_side"].values()) > 0 for r in total))
        # The lower bound rounds to 5.00 but falls short of the margin.
        self.assertEqual(rows["total/fanout/linux-x64"]["status"], "slower")
        self.assertEqual(rows["total/fanout-forward/linux-x64"]["status"], "regression")

    def test_saved_write_counts(self):
        writes = json.loads(check.SAVED.with_name("writes.json").read_bytes())
        self.assertEqual(writes.keys(), self.data["maps"].keys())
        for key, pair in writes.items():
            sidecar = self.data["maps"][key]
            files = len(self.data["inputs"][key.split("/")[0]]["files"])
            self.assertEqual(pair["plain"]["syscw"], 1)
            self.assertEqual(pair["plain"]["wchar"], self.data["outputs"][key]["bytes"])
            self.assertEqual(pair["mapped"]["wchar"] - pair["plain"]["wchar"], sidecar["bytes"])
            self.assertEqual(pair["mapped"]["syscw"], 11 + 3 * files + 4 * sidecar["functions"])

    def test_broken_evidence(self):
        data = self.data
        first = data["results"]["total/ojq/linux-x64"]["before"]
        for obj, key, value, message in [
            (data, "failures", [{"round": 1}], "failed study"),
            (data["environment"], "affinity", [2, 18], "affinity"),
            (data["pair_order_first_side"][0], 0, "fake/after", "schedule"),
            (data["inputs"]["ojq"], "files", [], "inputs"),
            (data["compilers"][run.REVISIONS[1]], "sha256", "a" * 64, "compilers"),
            (data["outputs"]["oil/linux-arm64"], "bytes", 1, "compiler output"),
            (first, "samples_ns", first["samples_ns"][:-1], "61 durations"),
            (first["warmups_ns"], 0, True, "nanoseconds"),
            (data, "results", {}, "matrix"),
        ]:
            with self.subTest(field=key):
                old, obj[key] = obj[key], value
                with self.assertRaisesRegex(ValueError, message):
                    check.analyze(data)
                obj[key] = old

    def test_preflight_failure_retained(self):
        report = {"failures": []}
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(run.language, "runner", return_value=[]),
            patch.object(run.language, "invoke", side_effect=ValueError("bad build")),
            self.assertRaisesRegex(ValueError, "bad build"),
        ):
            run.collect(Path(tmp), report)
        failure, = report["failures"]
        self.assertEqual(failure["preflight"][0], run.REVISIONS[0])
        self.assertEqual(failure["error"], "bad build")
        self.assertNotIn("results", report)

    def test_changed_output_stops_collection(self):
        key = "total/records/linux-x64"
        report = {"environment": {}, "failures": []}
        # Both preflight images and the first warmup pair match.
        image = b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\x00"
        builds = iter([image] * 4 + [image + b"x"])

        def build(compiler, directory, case, target):
            data = next(builds)
            (directory / "image").write_bytes(data)
            return 100, data

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(run, "jobs", return_value={key: ("old", "new", "records", run.HOST)}),
            patch.object(run.language, "runner", return_value=[]),
            patch.object(run.language, "execute"),
            patch.object(run.language, "invoke", side_effect=build),
            self.assertRaisesRegex(ValueError, "output changed"),
        ):
            run.collect(Path(tmp), report)
        failure, = report["failures"]
        self.assertEqual(failure["round"], 2)
        self.assertEqual(failure["key"], key)
        for series in report["results"][key].values():
            self.assertEqual(series, {"warmups_ns": [100], "samples_ns": []})


if __name__ == "__main__":
    unittest.main()
