"""Check the receipts, saved evidence and rejection paths without running Oil."""

from collections import Counter
import unittest

from . import cases, check, run


def saved(name):
    return check.reads.read(run.HERE / name)


class ArrayUpdates(unittest.TestCase):
    def test_receipts(self):
        # Misses still consume ticks. Invalid days return the first bad ID and
        # preserve the old row even when the proposed clear would have succeeded.
        self.assertEqual(cases.expected("pulses", ["0304/"], once=True)["stdout"],
                         "3\n0\n0\n2\n2\n18446744073709551615\n")
        self.assertEqual(cases.expected("pulses", ["21"])["stdout"],
                         "0\n32768\n32767\n0\n0\n0\n")
        for args in (["/", "7", "1"], ["6", "/", "1"]):
            self.assertEqual(cases.expected("roster", args)["stdout"],
                             "11\n12\n13\n14\n15\n16\n17\n16384\n18446744073709551615\n")
        self.assertEqual(cases.expected("roster", ["016", "176", "592"], once=True)["stdout"],
                         "0\n5\n13\n14\n15\n16\n2\n1\n7\n")

    def test_workload(self):
        counts = {"pulses": [(62, 2, 0), (62, 2, 0), (32, 32, 0), (0, 64, 0)],
                  "roster": [(125, 1, 1), (80, 16, 16), (0, 64, 0), (64, 0, 64)]}
        for name, traces in cases.TRACES.items():
            for args, expected in zip(traces.values(), counts[name], strict=True):
                self.assertEqual({len(arg) for arg in args}, {64})
                model = cases.expected(name, args)
                self.assertEqual((model["hits_per_batch"], model["first_misses"],
                                  model["second_misses"]), expected)
            self.assertEqual(len(list(cases.probes(name))), 263 if name == "pulses" else 356)
        self.assertEqual(Counter(cases.TRACES["pulses"]["hot"][0])["0"], 56)

    def test_archive(self):
        check.verify_archive()
        output = check.markdown(saved("raw.json"), saved("repeat.json"))
        self.assertEqual(output, (run.HERE / "results.md").read_text())

    def test_balance_and_intervals(self):
        for study, ranks in ((run.MAIN, [24, 41]), (run.REPEAT, [10, 23])):
            pairs, _ = study
            self.assertEqual(check.compare.interval(range(1, pairs + 1)), ranks)
            rows = list(run.schedule(study))
            self.assertEqual(len(rows), pairs + 2)
            self.assertEqual(len(list(run.jobs())), 16)
            for row in rows:
                self.assertCountEqual([key for key, _ in row], run.jobs())
            for job in run.jobs():
                orders = [dict(row)[job] for row in rows]
                self.assertCountEqual(orders[:2], ["LN", "NL"])
                self.assertCountEqual(orders[2:], ["LN", "NL"] * (pairs // 2))

    def test_normalize_by_order_and_drop_only_warmups(self):
        data = saved("repeat.json")
        for row in data["rounds"][2:]:
            for item in row["samples"]:
                item[2:] = [100, 125] if item[1] == "LN" else [90, 100]
        for result in check.analyze(data, run.REPEAT).values():
            self.assertEqual(result["by_order"], [25, -10])
            self.assertEqual(result["paired_median_pct"], 7.5)
            self.assertEqual((result["wins"], result["ties"], result["losses"]), (16, 0, 16))

    def test_rejections(self):
        for change in ("image", "compiler", "trace", "receipt", "probes", "affinity", "order",
                       "warmup", "time", "load", "window", "missing"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                report = saved("repeat.json")
                plan = report["plan"]["programs"]["roster"]
                rows = report["rounds"]
                if change == "image":
                    report["manifest"]["programs"]["pulses"]["images"]["N-linux-arm64"]["function_bytes"] -= 1
                elif change == "compiler":
                    report["plan"]["revision"] = "0" * 40
                elif change == "trace":
                    plan["traces"]["first"]["args"].pop()
                elif change == "receipt":
                    plan["traces"]["second"]["stdout"] = ""
                elif change == "probes":
                    plan["probes"] -= 1
                elif change == "affinity":
                    rows[2]["end"]["affinity"] = [30]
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
