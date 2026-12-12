"""Check the archived runs and exercise rejection paths without running Oil."""

import unittest

from . import cases, check, run


class ArrayReads(unittest.TestCase):
    def test_oracle(self):
        counts = {"fares": [62, 0, 32], "shifts": [125, 0, 80]}
        for name, hits in counts.items():
            for profile, good, bad in zip(("mostly", "miss", "mixed"), hits, (2, 64, 32), strict=True):
                args = cases.TRACES[name][profile]
                self.assertEqual(len(args[0]), 64)
                model = cases.expected(name, args)
                self.assertEqual(model["hits"], good * 16384)
                self.assertEqual(model["misses"], bad * 16384)
        self.assertEqual(cases.expected("fares", ["03"])["stdout"], "7208960\n0\n0\n")
        self.assertEqual(cases.expected("shifts", ["01", "02"])["stdout"], "1048576\n0\n0\n")
        for args in (["/", "8"], ["7", "/"]):
            self.assertEqual(cases.expected("shifts", args)["stdout"],
                             "0\n16384\n18446744073709551615\n")

    def test_archive(self):
        for line in (run.HERE / "SHA256SUMS").read_text().splitlines():
            digest, path = line.split()
            self.assertEqual(run.selfhost.sha((run.HERE / path).read_bytes()), digest)
        reports = [check.read(run.HERE / name) for name in ("raw.json", "repeat.json")]
        self.assertEqual(check.markdown(*reports) + "\n", (run.HERE / "results.md").read_text())

    def test_schedule_and_ranks(self):
        for study, ranks in ((run.MAIN, [24, 41]), (run.REPEAT, [10, 23])):
            count, _ = study
            self.assertEqual(check.compare.interval(range(1, count + 1)), ranks)
            rounds = list(run.schedule(study))
            self.assertEqual(len(rounds), count + 2)
            for row in rounds:
                self.assertCountEqual([job for job, _ in row], run.jobs())
            for job in run.jobs():
                orders = [dict(row)[job] for row in rounds]
                self.assertCountEqual(orders[:2], ["LN", "NL"])
                self.assertCountEqual(orders[2:], ["LN", "NL"] * (count // 2))

    def test_order_and_warmups(self):
        report = check.read(run.HERE / "repeat.json")
        job = "run/fares/miss"
        for row in report["rounds"][2:]:
            item = next(entry for entry in row if entry[0] == job)
            item[2:] = [100, 125] if item[1] == "LN" else [90, 100]
        result = check.analyze(report, run.REPEAT)[job]
        self.assertEqual(result["by_order"], [25, -10])
        self.assertEqual(result["paired_median_pct"], 7.5)
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual((result["wins"], result["ties"], result["losses"]), (16, 0, 16))

    def test_reject_changes(self):
        for key in ("image", "args", "oracle", "cpu", "order", "warmup", "duration", "round"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                report = check.read(run.HERE / "raw.json")
                trace = report["plan"]["programs"]["shifts"]["traces"]["mostly"]
                rows = report["rounds"]
                if key == "image":
                    report["manifest"]["programs"]["fares"]["images"]["N-linux-arm64"]["bytes"] -= 1
                elif key == "args":
                    trace["args"].pop()
                elif key == "oracle":
                    trace["stdout"] = ""
                elif key == "cpu":
                    report["end"]["affinity"] = [28]
                elif key == "order":
                    rows[-1][0][1] = rows[-1][0][1][::-1]
                elif key == "warmup":
                    rows[0].pop()
                elif key == "duration":
                    rows[3][0][2] = True
                elif key == "round":
                    rows.pop()
                check.analyze(report, run.MAIN)
