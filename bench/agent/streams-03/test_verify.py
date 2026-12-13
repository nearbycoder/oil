"""Check the published evidence and catch failures in the parity and timing protocol."""

from copy import deepcopy
from io import BytesIO
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from bench import gaps
from . import cases, inside, run, verify


class Evidence(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = run.baseline.read_json(run.HERE / "plan.json")
        cls.records = run.study.read(run.HERE)

    def test_tables_and_pairing(self):
        result = "\n".join(verify.markdown(self.plan, self.records)) + "\n"
        self.assertEqual(result, (run.HERE / "results.md").read_text())
        for record in self.records:
            tasks = verify.check_rounds(self.plan, record, record["seed"])
            self.assertEqual(len(tasks), 14)
            for trials in tasks.values():
                self.assertCountEqual(("".join(r) for r in trials), run.ORDERS)
                self.assertEqual(len(trials), 120)
                for side in verify.PEERS:
                    ref = gaps.paired_wall([r["O"] for r in trials], [r[side] for r in trials])
                    actual = verify.paired(trials, side)
                    self.assertEqual(actual["interval"], ref["interval_95_ms"])
                    self.assertEqual(actual["delta"], ref["median_ms"])
                    for k in ("wins", "ties", "losses"):
                        self.assertEqual(actual[k], ref[k])

    def test_pins(self):
        for path in (("oil", "flags", 0), ("oil", "compilers", "current", "stage1_and_rebuild", "sha256"),
                     ("oil", "sources", "ogrep", 1, 0), ("oil", "images", "scalar/ojq", "sha256"),
                     ("peers", "images", "bawk", "sha256"), ("inputs", "tree", "sha256"),
                     ("cases", "delay", "commands", "N", 2), ("cases", "oversized", "mode")):
            with self.subTest(path=path):
                plan = deepcopy(self.plan)
                item = plan
                for key in path[:-1]:
                    item = item[key]
                item[path[-1]] = "changed"
                with self.assertRaisesRegex(ValueError, "plan"):
                    verify.check_plan(plan)

    def test_bad_peer_before_execution(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "lab"
            out.mkdir()
            (root / "bjq").write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "bjq"):
                run.peers(out, root, self.plan["peers"])

    def test_reject_incorrect_checks_including_unsupported(self):
        for side, task, key, value in (
            ("O", "bad-tail", "stderr", ""), ("B", "bad-script", "exit", 1),
            ("N", "no-counts", "exit", 0), ("S", "oversized", "exit", 0),
            ("R", "latency", "stdout", "f" * 64), ("S", "prefix", "stderr", "warning")
        ):
            with self.subTest(task=task):
                observed = deepcopy(self.records[0]["preflight"])
                observed[side][task][key] = value
                with self.assertRaises(ValueError):
                    verify.check_parity(self.plan, observed)
        observed = dict(reversed(self.records[0]["preflight"].items()))
        with self.assertRaisesRegex(ValueError, "baseline order"):
            verify.check_parity(self.plan, observed)

    def test_reject_missing_and_swapped_launches(self):
        record = deepcopy(self.records[0])
        rows = record["rounds"]
        # Swapping the same task's orders keeps all five-way permutations intact.
        a = rows[2]["trials"][0]
        b = next(t for t in rows[3]["trials"] if t[0] == a[0])
        a[1:], b[1:] = b[1:], a[1:]
        with self.assertRaisesRegex(ValueError, "launch order"):
            verify.check_rounds(self.plan, record, record["seed"])
        a[1:], b[1:] = b[1:], a[1:]
        rows.pop()
        with self.assertRaises(ValueError):
            verify.check_rounds(self.plan, record, record["seed"])

    def test_reject_bad_samples(self):
        for i, column, value in ((0, 4, "0" * 64), (2, 3, False), (3, 4, "abc"),
                                 (4, 0, 1), (5, 1, 123), (6, 2, 0)):
            with self.subTest(round=i):
                record = deepcopy(self.records[0])
                record["rounds"][i]["trials"][0][2][column] = value
                with self.assertRaises(ValueError):
                    verify.check_rounds(self.plan, record, record["seed"])

    def test_reject_impossible_windows(self):
        records = deepcopy(self.records)
        records[1]["rounds"][0]["unix_ns"] = records[0]["end"]["unix_ns"]
        with self.assertRaisesRegex(ValueError, "overlapping"):
            verify.audit(self.plan, records)
        records[0]["rounds"][1]["unix_ns"] = records[0]["rounds"][0]["unix_ns"] + 1
        with self.assertRaisesRegex(ValueError, "window"):
            verify.audit(self.plan, records)


class Oracles(TestCase):
    def test_prefix_and_plain_field_rules(self):
        data = b"a,9e,z\nb,95kg,y\nc, 9.5E1 ,x\nd,094,w\ne,word,v\nmissing\n\nf,97"
        self.assertEqual(cases.csv_output(data, False), b"z a\ny b\nx c\nv e\n f\n")
        self.assertEqual(cases.csv_output(data, True), b"y b\nx c\n f\n")

    def test_tree_bytes_counts_and_order(self):
        with TemporaryDirectory() as tmp:
            tree = Path(tmp)
            (tree / "b.oil").write_bytes(b"needs { needs {\nneeds {")
            (tree / "a.py").write_bytes(b"needs {\n")
            info, hits, paths = cases.tree_oracles(tree)
            self.assertEqual(hits, b"./a.py:1\n./b.oil:2\n")
            self.assertEqual(paths, b"./b.oil\n")
            (tree / "a.py").write_bytes(b"other {\n")
            self.assertNotEqual(cases.tree_oracles(tree)[0], info)

    def test_live_meter_requires_exit_output_and_clean_stderr(self):
        # Simulate an exec failure, wrong bytes and extra stderr before saving any samples.
        case = dict(input="tree", unordered=True, commands={"O": ["/lab/optimized/ofd"]},
                    expected={"O": dict(exit=0, diagnostic=False)})
        line = b"1.0000 0.5000 512\n"
        for status, data, stderr in ((1, b"a\n", line), (0, b"b\n", line),
                                     (0, b"a\n", b"warning\n" + line)):
            def launch(cmd, stdout, **kwargs):
                stdout.write(data)
                return CompletedProcess(cmd, status, stderr=stderr)

            with self.subTest(status=status, data=data, stderr=stderr), \
                    patch.object(inside.subprocess, "run", launch), \
                    patch.object(inside.os, "memfd_create", return_value=None, create=True), \
                    patch.object(inside.os, "fdopen", return_value=BytesIO()), \
                    self.assertRaises(ValueError):
                inside.invoke("extension", case, "O", b"a\n", timed=True)

    def test_only_listing_order_is_free(self):
        data = b"b\na\na\n"
        self.assertEqual(inside.normalized(data, False), data)
        self.assertEqual(inside.normalized(data, True), b"a\na\nb\n")
        with self.assertRaises(ValueError):
            inside.normalized(data[:-1], True)
