"""Check the fresh archive, its relation to the prior run and its isolation."""

import unittest

from . import check, run


def read(name):
    return check.previous.original.reads.read(run.HERE / name)


class ArrayArms(unittest.TestCase):
    def test_archive(self):
        with check.settings() as verification:
            verification.verify_archive()
            tables = verification.markdown(read("raw.json"), read("repeat.json"))
            self.assertEqual(tables, (run.HERE / "results.md").read_text())

    def test_controls(self):
        prior = check.previous.original.reads.read(run.previous.HERE / "raw.json")
        report = read("raw.json")
        self.assertEqual(report["plan"]["programs"], prior["plan"]["programs"])
        tools = report["manifest"]["tools"]
        self.assertEqual(tools["P"]["source"]["sha256"], run.CANDIDATE)
        self.assertNotEqual(tools["P"]["source"], tools["C"]["source"])
        for name, program in report["manifest"]["programs"].items():
            old = prior["manifest"]["programs"][name]
            self.assertEqual(program["lowered"], old["lowered"])
            for target in run.previous.base.TARGETS:
                images = program["images"]
                self.assertEqual(images[f"L-{target}"], old["images"][f"L-{target}"])
                self.assertEqual(images[f"C-{target}"], old["images"][f"P-{target}"])
                self.assertLess(images[f"P-{target}"]["bytes"], images[f"C-{target}"]["bytes"])

    def test_settings_are_scoped(self):
        prior = run.previous
        pins = prior.prior.CPU, prior.MAIN, prior.REPEAT, prior.PATCH, check.previous.MANIFEST
        with check.settings() as verification:
            self.assertEqual(verification.run.prior.CPU, 11)
            self.assertEqual(verification.run.PATCH, run.HERE / "candidate.patch")
            self.assertEqual(verification.MANIFEST, check.MANIFEST)
        self.assertEqual(pins, (prior.prior.CPU, prior.MAIN, prior.REPEAT, prior.PATCH,
                                check.previous.MANIFEST))

    def test_rejections(self):
        with check.settings() as verification:
            for key in ("cpu", "revision", "candidate", "image", "affinity", "order", "missing"):
                report = read("repeat.json")
                plan, rounds = report["plan"], report["rounds"]
                if key == "cpu":
                    plan["cpu"] = 14
                elif key == "revision":
                    plan["revision"] = run.previous.prior.REVISION
                elif key == "candidate":
                    plan["candidate_sha256"] = "0" * 64
                elif key == "image":
                    report["manifest"]["programs"]["pulses"]["images"]["C-linux-arm64"]["bytes"] += 1
                elif key == "affinity":
                    rounds[0]["end"]["affinity"] = [27]
                elif key == "order":
                    item = rounds[-1]["samples"][0]
                    item[1] = item[1][::-1]
                else:
                    rounds.pop()
                with self.subTest(key=key), self.assertRaises(ValueError):
                    verification.analyze(report, run.REPEAT)
