"""Check the archived three-way comparisons, controls and failure paths offline."""

import unittest

from . import check, run


def saved(filename):
    return check.original.reads.read(run.HERE / filename)


class FrameUpdates(unittest.TestCase):
    def test_archive(self):
        check.verify_archive()
        results = check.markdown(saved("raw.json"), saved("repeat.json"))
        self.assertEqual(results, (run.HERE / "results.md").read_text())

    def test_same_workloads_and_reference_images(self):
        previous = check.original.reads.read(run.prior.HERE / "raw.json")
        report = saved("raw.json")
        self.assertEqual(report["plan"]["programs"], previous["plan"]["programs"])
        tools = report["manifest"]["tools"]
        self.assertEqual(tools["P"]["source"]["sha256"], run.CANDIDATE)
        self.assertNotEqual(tools["C"]["source"], tools["P"]["source"])
        for name, program in report["manifest"]["programs"].items():
            old = previous["manifest"]["programs"][name]
            self.assertEqual(program["lowered"], old["lowered"])
            images = program["images"]
            for target in run.base.TARGETS:
                self.assertEqual(images[f"L-{target}"], old["images"][f"L-{target}"])
                self.assertEqual(images[f"C-{target}"], old["images"][f"N-{target}"])
                self.assertNotEqual(images[f"C-{target}"]["sha256"], images[f"P-{target}"]["sha256"])

    def test_schedule(self):
        jobs = list(run.jobs())
        self.assertEqual(len(jobs), 44)
        self.assertEqual(len(check.RUNTIME), 24)
        for job in run.prior.jobs():
            for pair in ("CP", "LP", "LC"):
                expected = pair != "CP" or not job.startswith("full/")
                self.assertEqual(f"{pair}/{job}" in jobs, expected)
        for study in (run.MAIN, run.REPEAT):
            rows = list(run.schedule(study))
            self.assertEqual(len(rows), study[0] + 2)
            for row in rows:
                self.assertCountEqual([key for key, _ in row], jobs)
            for key in jobs:
                orders = [dict(row)[key] for row in rows]
                both = [key[:2], key[:2][::-1]]
                self.assertCountEqual(orders[:2], both)
                self.assertCountEqual(orders[2:], both * (study[0] // 2))

    def test_intervals(self):
        for n, individual, family in ((64, [24, 41], (19, 46)), (32, [10, 23], (7, 26))):
            ranks = range(n, 0, -1)
            self.assertEqual(check.compare.interval(ranks), individual)
            self.assertEqual(check.simultaneous(ranks), family)
        with self.assertRaises(ValueError):
            check.simultaneous(range(6))

    def test_order_and_warmups(self):
        report = saved("repeat.json")
        for row in report["rounds"][2:]:
            for item in row["samples"]:
                item[2:] = [100, 125] if item[0][:2] == item[1] else [90, 100]
        for key, result in check.analyze(report, run.REPEAT).items():
            self.assertEqual(result["by_order"], [25, -10])
            self.assertEqual(result["paired_median_pct"], 7.5)
            self.assertEqual((result["wins"], result["ties"], result["losses"]), (16, 0, 16))
            if key in check.RUNTIME:
                self.assertEqual(result["simultaneous"], (-10, 25))

    def test_rejections(self):
        for change in ("image", "compiler", "revision", "patch", "trace", "probes", "receipt",
                       "affinity", "emulator", "order", "warmup", "time", "load", "window", "missing"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                report = saved("repeat.json")
                plan = report["plan"]
                program = plan["programs"]["roster"]
                rows = report["rounds"]
                if change == "image":
                    report["manifest"]["programs"]["pulses"]["images"]["P-linux-arm64"]["bytes"] -= 1
                elif change == "compiler":
                    report["manifest"]["tools"]["P"]["linux-x64"]["sha256"] = "0" * 64
                elif change == "revision":
                    plan["revision"] = run.prior.REVISION
                elif change == "patch":
                    plan["patch"]["sha256"] = "0" * 64
                elif change == "trace":
                    program["traces"]["first"]["args"].pop()
                elif change == "probes":
                    program["probes"] -= 1
                elif change == "receipt":
                    program["traces"]["second"]["stdout"] = ""
                elif change == "affinity":
                    rows[2]["end"]["affinity"] = [30]
                elif change == "emulator":
                    report["host"]["qemu"] = "none"
                elif change == "order":
                    item = rows[-1]["samples"][0]
                    item[1] = item[1][::-1]
                elif change == "warmup":
                    rows[0]["samples"].pop()
                elif change == "time":
                    rows[3]["samples"][0][2] = True
                elif change == "load":
                    report["start"]["load"][2] = float("nan")
                elif change == "window":
                    rows[1]["end"] = rows[0]["end"]
                elif change == "missing":
                    rows.pop()
                check.analyze(report, run.REPEAT)
