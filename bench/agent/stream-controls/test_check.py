"""Offline checks for the paired stream measurements."""

from itertools import combinations
import unittest

from . import check, run


class Controls(unittest.TestCase):
    def test_balanced_and_complete(self):
        for pairs, trials in (run.SCREEN, run.REPEAT):
            for _, seed in trials:
                rounds = list(run.schedule(seed, pairs))
                self.assertEqual(len(rounds), pairs + 2)
                for row in rounds:
                    self.assertCountEqual([key for key, _ in row], run.TASKS)
                for key in run.TASKS:
                    orders = [dict(row)[key] for row in rounds]
                    self.assertCountEqual(orders[:2], ["AB", "BA"])
                    self.assertCountEqual(orders[2:], ["AB", "BA"] * (pairs // 2))

    def test_exact_order_test(self):
        # Enumerate assignments independently, including a tie and position bias.
        slots = [(2, 1), (3, 4), (7, 7), (3, 4), (3, 1), (1, 2), (1, 3), (1, 2)]
        trials = []
        for first in combinations(range(len(slots)), len(slots) // 2):
            trials.append([("AB", x, y) if i in first else ("BA", y, x)
                           for i, (x, y) in enumerate(slots)])
        scores = [abs(sum((a < b) - (a > b) for _, a, b in t)) for t in trials]
        for trial, score in zip(trials, scores):
            self.assertEqual(check.order_test(trial),
                             sum(s >= score for s in scores) / len(scores))

    def test_warmups_do_not_enter_results(self):
        report = check.read(run.HERE / "raw.json")
        expected = check.analyze(report, run.SCREEN)
        report["batches"][0]["rounds"][0][0][2][0] = 500_000_000
        self.assertEqual(check.analyze(report, run.SCREEN), expected)

    def test_reject_changes(self):
        for change in ("build", "input", "stdout", "command", "batch", "cpu", "load",
                       "order", "warmup", "round", "duration", "precision"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                report = check.read(run.HERE / "repeat.json")
                plan = report["plan"]
                batch = report["batches"][0]
                rounds = batch["rounds"]
                if change == "build":
                    plan["builds"]["B"]["images"]["ojq"]["sha256"] = "0" * 64
                elif change == "input":
                    plan["inputs"]["csv"]["bytes"] -= 1
                elif change == "stdout":
                    plan["cases"]["paths"]["stdout"]["sha256"] = "0" * 64
                elif change == "command":
                    plan["cases"]["count"]["args"][-1] = "fn"
                elif change == "batch":
                    batch["sink"] = "file"
                elif change == "cpu":
                    batch["end"]["affinity"] = [27]
                elif change == "load":
                    batch["start"]["loadavg"][0] = float("nan")
                elif change == "order":
                    rounds[-1][0][1] = rounds[-1][0][1][::-1]
                elif change == "warmup":
                    rounds[0].pop()
                elif change == "round":
                    rounds.pop()
                elif change == "duration":
                    rounds[4][1][3][0] = 0
                elif change == "precision":
                    rounds[4][1][3][1] += 1
                check.analyze(report, run.REPEAT)
