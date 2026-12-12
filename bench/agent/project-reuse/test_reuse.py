"""Check the published timing and trace evidence without running the driver."""

import json
import unittest
from pathlib import Path

from . import run


class ProjectReuseTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path(__file__).with_name("local.json").read_bytes())

    def test_sample_shape_and_summary(self):
        samples = self.data["samples_ns"]
        self.assertEqual(self.data["samples_sha256"], run.graph.sample_digest(samples))
        self.assertEqual(self.data["summary"], run.summarize(samples))
        samples["diamond/outside/full"]["new"]["clean"].pop()
        with self.assertRaises(ValueError):
            run.summarize(samples)

    def test_unrelated_function(self):
        for group in self.data["audit"].values():
            base = group["base"]
            edit = group["outside"]
            self.assertNotEqual(edit["lock"], base["lock"])
            self.assertNotEqual(edit["check"], base["check"])
            self.assertNotEqual(edit["images"]["full"], base["images"]["full"])
            self.assertEqual(edit["images"]["standalone"], base["images"]["standalone"])
            self.assertEqual(edit["suite"], base["suite"])
            self.assertIn("build-runner", edit["traces"]["old/full"]["changed"])
            self.assertEqual(edit["traces"]["new/full"]["changed"],
                             ["pack", "discover", "check", "run", "report"])

    def test_rebuild_even_if_report_or_bytes_match(self):
        for group in self.data["audit"].values():
            base = group["base"]
            self.assertEqual(group["constant"]["check"], base["check"])
            self.assertEqual(group["constant"]["suite"]["failed"], 2)
            self.assertEqual(group["signature"]["images"], base["images"])
            for job, image in (("api", "api"), ("full", "standalone")):
                self.assertNotEqual(group["constant"]["images"][image], base["images"][image])
                for edit in ("signature", "constant", "test", "manifest"):
                    trace = group[edit]["traces"]["new/" + job]
                    self.assertEqual(trace["changed"], ["pack", "discover", "check", "build-runner", "run", "report"])
                    self.assertEqual(trace["repeat"], ["pack", "discover", "run", "report"])

    def test_rejected_edits(self):
        for group in self.data["audit"].values():
            for name, case in group.items():
                if name.startswith("bad-"):
                    self.assertFalse(case["check"]["ok"])
                    self.assertNotIn("images", case)
                    for traces in case["traces"].values():
                        for calls in traces.values():
                            self.assertEqual(calls[-1], "check")
                            self.assertNotIn("build-runner", calls)
                            self.assertNotIn("run", calls)


if __name__ == "__main__":
    unittest.main()
