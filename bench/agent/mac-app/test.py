"""Audit the recorded pin as well as errors that can hide behind a median."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import measure


class Measurements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = (HERE / "apple-m6.json").read_bytes()
        cls.report = json.loads(cls.raw)

    def test_recording(self):
        self.assertEqual(measure.sha(self.raw),
                         "5f1b2b586567b223a0bbcc4aff90abac04b6b6a1d9ed11b67f5f404a1fbd1f0e")
        measure.verify(self.report)

    def test_reject_incomplete_or_inconsistent_run(self):
        for name, change, message in (
            ("schedule", lambda r: r["rows"].pop(12), "schedule"),
            ("lock", lambda r: r["projects"]["window"]["locks"].update({"Oil.lock": "0" * 64}),
             "split"),
            ("warm", lambda r: r["rows"][2]["cache"].update(host=False), "cache"),
            ("cold", lambda r: r["rows"][0]["cache"].update(sdk=True), "cache"),
            ("object", lambda r: r["rows"][7].update(objectSha256="a" * 64), "object drift"),
            ("missing", lambda r: r["rows"][-1]["milliseconds"].pop("diskImage"), "stage"),
            ("time", lambda r: r["rows"][0].update(wallMs=1), "build time"),
            ("summary", lambda r: r["medians"]["window"].update(wallMs=0), "medians"),
        ):
            with self.subTest(case=name):
                altered = deepcopy(self.report)
                change(altered)
                with self.assertRaisesRegex(ValueError, message):
                    measure.verify(altered)

    def test_reject_rendering_and_counter_drift(self):
        for phase, key, value, message in (
            ("initial", "timerEvents", 5, "timer activity"),
            ("initial", "cpuPercent", 40, "CPU sample"),
            ("second", "framesCopied", 0, "rendering"),
            ("second", "bitmapAllocations", 1, "bitmap"),
            ("second", "physicalFootprintBytes", 0, "memory"),
        ):
            with self.subTest(counter=key):
                altered = deepcopy(self.report)
                row = next(r for r in altered["rows"]
                           if r["variant"] == "menu-crude" and "profile" in r)
                row["profile"][phase][key] = value
                with self.assertRaisesRegex(ValueError, message):
                    measure.verify(altered)


if __name__ == "__main__":
    unittest.main()
