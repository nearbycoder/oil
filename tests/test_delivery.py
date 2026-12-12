"""Check the delivery studies against the independently measured tools."""

import json
from pathlib import Path
import statistics
import unittest

from bench import delivery, gaps, run, streams


def read(name):
    return json.loads((Path(__file__).parents[1] / "bench/results/history" / (name + ".json")).read_bytes())


class DeliveryStudy(unittest.TestCase):
    def test_archived_measurements(self):
        data, expected = streams.fixtures()
        for name, revision in (("flow", delivery.BEFORE_SEEK), ("seek", delivery.REVISIONS["after"])):
            study = read("delivery-" + name)
            env = study["environment"]
            self.assertEqual(env["revisions"], {"before": delivery.REVISIONS["before"], "after": revision})
            self.assertEqual(env["stdin_sha256"], run.sha(data))
            self.assertEqual(env["columns"], gaps.COLUMNS)
            self.assertEqual((env["runs"], env["warmups"]), (31, 2))
            self.assertNotEqual(env["reader"], env["writer_when_split"])
            self.assertEqual(set(study["results"]), {"shared", "split", "file", "temporary", "disk"})
            for mode, cases in study["results"].items():
                pipe = mode in ("shared", "split", "file")
                self.assertEqual(set(cases), set(delivery.CASES if pipe else ("usage", "apparent")))
                before = read("streams-3" if pipe else "freestanding-parity200-3")
                after = read(("streams-" if pipe else "freestanding-") + name + "-1")
                for case, row in cases.items():
                    with self.subTest(build=name, mode=mode, case=case):
                        task = after["results"][case]
                        self.assertEqual(row["sha256"], task["sha256"])
                        if pipe:
                            self.assertEqual(row["sha256"], run.sha(expected[case]))
                        image, *args = task["tools"]["oil"]["command"]
                        tool = Path(image).name
                        self.assertEqual(row["args"], args)
                        self.assertEqual(set(row["tools"]), {"before", "after", "gnu"})
                        for side, result in row["tools"].items():
                            reference = before if side == "before" else after
                            peer = tool[1:] if side == "gnu" else "oil"
                            digest = reference["results"][case]["tools"][peer]["executable_sha256"]
                            self.assertEqual(env["images"][side + "/" + tool], digest)
                            samples = result["samples"]
                            self.assertEqual(len(samples), env["runs"])
                            for sample in samples:
                                gaps.check_measurements(sample, case)
                            self.assertEqual(result["median"], list(map(statistics.median, zip(*samples, strict=True))))
