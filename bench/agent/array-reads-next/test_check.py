"""Exercise the archived three-way comparisons offline."""

import unittest

from . import check, run


class DirectReads(unittest.TestCase):
    def test_archive(self):
        for line in (run.HERE / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split()
            self.assertEqual(run.selfhost.sha((run.HERE / name).read_bytes()), digest)
        reports = [run.original.read(run.HERE / f) for f in ("raw.json", "repeat.json")]
        self.assertEqual(check.markdown(*reports) + "\n", (run.HERE / "results.md").read_text())
        for report in reports:
            manifest = report["manifest"]
            for name, images in manifest["images"].items():
                previous = manifest["previous"]["programs"][name]["images"]
                for target in run.base.TARGETS:
                    self.assertEqual(images[f"L-{target}"], previous[f"L-{target}"])
                    self.assertNotEqual(images[f"N-{target}"], previous[f"N-{target}"])

    def test_balance(self):
        jobs = list(run.jobs())
        self.assertEqual(len(jobs), 30)
        for job in run.base.jobs():
            if job.startswith("run/"):
                for pair in ("LP", "PN", "LN"):
                    self.assertIn(f"{pair}/{job}", jobs)
        for study in (run.MAIN, run.REPEAT):
            rows = list(run.schedule(study))
            for row in rows:
                self.assertCountEqual([key for key, _ in row], jobs)
            for key in jobs:
                orders = [dict(row)[key] for row in rows]
                both = [key[:2], key[:2][::-1]]
                self.assertCountEqual(orders[:2], both)
                self.assertCountEqual(orders[2:], both * (study[0] // 2))

    def test_every_reference_and_order(self):
        report = run.original.read(run.HERE / "repeat.json")
        for row in report["rounds"][2:]:
            for item in row:
                item[2:] = [100, 125] if item[0][:2] == item[1] else [90, 100]
        for result in check.analyze(report, run.REPEAT).values():
            self.assertEqual(result["by_order"], [25, -10])
            self.assertEqual(result["paired_median_pct"], 7.5)
            self.assertEqual((result["wins"], result["ties"], result["losses"]), (16, 0, 16))

    def test_rejections(self):
        for change in ("image", "compiler", "trace", "affinity", "schedule", "time", "missing"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                report = run.original.read(run.HERE / "repeat.json")
                if change == "image":
                    report["manifest"]["images"]["fares"]["N-linux-arm64"]["bytes"] -= 1
                elif change == "compiler":
                    report["plan"]["direct"] = run.COMBINED
                elif change == "trace":
                    report["plan"]["programs"]["fares"]["traces"]["mostly"]["args"].pop()
                elif change == "affinity":
                    report["start"]["affinity"] = [28]
                elif change == "schedule":
                    report["rounds"][0].reverse()
                elif change == "time":
                    report["rounds"][-1][0][2] = True
                elif change == "missing":
                    report["rounds"].pop()
                check.analyze(report, run.REPEAT)
