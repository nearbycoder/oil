"""Exercise the pass criteria offline with archives and synthetic measurements."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import controls, gate, orders, replay

lab, study = replay.lab, replay.study
REVISION = replay.checked.REVISION


def pins(rounds):
    plan = study.read(replay.checked.HERE)[0]["plan"]
    return dict(build=plan["build"], rounds=rounds,
                images={name: plan["images"][name] for name in plan["sources"]},
                sources={p: digest for files in plan["sources"].values() for p, digest in files})


def synthetic(directory, seed):
    i = lab.SEEDS.index(seed)
    record = study.read(replay.checked.HERE)[i]
    record["plan"] = deepcopy(lab.protocol())
    for key in ("preflight", "postflight"):
        record[key] = {task: dict.fromkeys("OBN", case["stdout"]["sha256"])
                       for task, case in record["plan"]["cases"].items()}
    record["rounds"] = []
    now = 1_000_000_000 * (1 + i)
    for order in lab.schedule(seed):
        trials = []
        for task, sides in order:
            times = {"O": 1000, "B": 2000 if sides.index("O") < sides.index("B") else 3000,
                     "N": 4000 + i * 100}
            trials.append([task, sides, *([times[s], 1000, 10] for s in sides)])
        record["rounds"].append(dict(unix_ns=now, loadavg=[0, 0, 0], trials=trials))
        now += 1_000_000
    record["end"] = dict(unix_ns=now, loadavg=[0, 0, 0])
    return record


class Passes(TestCase):
    def test_launch_order_separates_losses_and_ties(self):
        with replay.protocol(pins(36), REVISION, 36):
            samples = study.verify([synthetic(None, seed) for seed in lab.SEEDS])
            for trial in samples[0]["usage"]:
                trial["O"][0] = 3000
            rows = list(orders.order_rows(samples))
            self.assertEqual(len(rows), 32)
            self.assertEqual(rows[0][:8], (1, "usage", "B", True, 0, 0, 18, 1000))
            self.assertEqual(rows[1][:8], (1, "usage", "B", False, 0, 18, 0, 0))

    def test_stream_controls_complete_the_original_comparison(self):
        primary = lab.protocol()
        with controls.stream_protocol(pins(36), REVISION, 36) as plan:
            self.assertEqual(set(plan["cases"]), {"dense", "numbered", "paths", "names", "sum", "tsv"})
            self.assertEqual(set(lab.suite.CASES), set(plan["cases"]) | set(lab.REPEAT))
            records = [synthetic(None, seed) for seed in lab.SEEDS]
            self.assertEqual(len(study.verify(records)[0]), 6)
            records[0]["preflight"]["paths"]["O"] = "0" * 64
            with self.assertRaises(ValueError):
                study.verify(records)
        self.assertEqual(lab.protocol(), primary)

    def test_archived_protocol_and_verdict(self):
        original = lab.protocol()
        with replay.protocol(pins(36), REVISION, 36) as plan:
            records = study.read(replay.checked.HERE)
            for record in records:
                old = record["plan"]
                self.assertEqual(plan, {**old, "harness": plan["harness"]})
                record["plan"] = deepcopy(plan)
            result = "\n".join(replay.markdown(records))
            self.assertIn("**FAIL** — 2 of 20", result)
            self.assertEqual(result.count("| inconclusive |"), 9)
        self.assertEqual(lab.protocol(), original)

    def test_zero_including_endpoints_is_inconclusive(self):
        for interval in ((-100, 0), (0, 100), (-100, 100), (0, 0)):
            self.assertEqual(replay.verdict(interval), "inconclusive")
        self.assertEqual(replay.verdict((-200, -100)), "Oil faster")
        self.assertEqual(replay.verdict((100, 200)), "Oil slower")

    def test_long_schedule_splits_and_single_miss(self):
        with replay.protocol(pins(120), REVISION, 120):
            records = [synthetic(None, seed) for seed in lab.SEEDS]
            for tasks in study.verify(records):
                self.assertEqual(len(tasks), 9)
                for trials in tasks.values():
                    self.assertEqual(len(trials), 120)
                    for i in range(0, 120, 6):
                        self.assertCountEqual(["".join(t) for t in trials[i:i + 6]], lab.ORDERS)
                    result = study.paired(trials, "B")
                    self.assertEqual(result["order"], [-1000, -2000])
                    self.assertEqual(result["interval"], [-2000, -1000])
                    self.assertEqual(result["blocks"], [-1500, -1500])
            self.assertIn("**PASS** — 20 of 20", "\n".join(replay.markdown(records)))
            self.assertEqual(list(gate.blockers(study.verify(records))), [])
            for row in records[1]["rounds"][2:]:
                trial = next(t for t in row["trials"] if t[0] == "usage")
                trial[2 + trial[1].index("N")][0] = 1000
            self.assertIn("**FAIL** — 19 of 20", "\n".join(replay.markdown(records)))
            issue, = gate.blockers(study.verify(records))
            self.assertIn("Run 2 usage vs native", issue)
            self.assertIn("inconclusive", issue)
            records[1]["rounds"].pop()
            with self.assertRaises(ValueError):
                study.verify(records)

    def test_reject_changed_evidence_and_pins(self):
        with replay.protocol(pins(36), REVISION, 36):
            for path, value in [(("plan", "images", "ojq", "bytes"), 1),
                                (("plan", "images", "bdu", "bytes"), 1),
                                (("plan", "cases", "compare", "commands", "O", 2), ".ok"),
                                (("plan", "strict"), []), (("preflight", "usage", "B"), "bad"),
                                (("postflight", "filter", "N"), "bad")]:
                records = [synthetic(None, seed) for seed in lab.SEEDS]
                for item in records:
                    for key in path[:-1]:
                        item = item[key]
                    item[path[-1]] = value
                with self.subTest(path=path), self.assertRaises(ValueError):
                    study.verify(records)
        for revision, rounds in [("0" * 40, 36), (REVISION, 120)]:
            with self.assertRaises(ValueError), replay.protocol(pins(36), revision, rounds):
                self.fail()
        bad = pins(36)
        bad["images"]["bdu"] = bad["images"]["odu"]
        with self.assertRaises(ValueError), replay.protocol(bad, REVISION, 36):
            self.fail()

    def test_cli_round_trip_without_binaries(self):
        with TemporaryDirectory() as tmp, redirect_stderr(StringIO()):
            args = ["replay", "--revision", REVISION, "--directory", tmp, "--rounds", "120"]
            collected, audited = StringIO(), StringIO()
            with patch("sys.argv", [*args, "--collect", tmp]), redirect_stdout(collected), \
                    patch.object(replay, "resolve", return_value=REVISION), \
                    patch.object(replay, "pin", return_value=pins(120)), \
                    patch.object(lab, "collect", side_effect=synthetic) as collect:
                replay.main()
                self.assertEqual([c.args for c in collect.call_args_list],
                                 [(Path(tmp), seed) for seed in lab.SEEDS])
                with self.assertRaises(SystemExit):
                    replay.main()
            with patch("sys.argv", args), redirect_stdout(audited), \
                    patch("subprocess.Popen", side_effect=AssertionError):
                replay.main()
            self.assertIn("**PASS**", collected.getvalue())
            self.assertEqual(audited.getvalue(), collected.getvalue())
            for invalid in ("30", "37", "121"):
                with patch("sys.argv", [*args[:-1], invalid]), self.assertRaises(SystemExit):
                    replay.main()
