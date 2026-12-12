"""Check the command study without benchmarking or fetching any programs."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench.agent.commands import run


def completed(out, code=0, stderr=b""):
    return subprocess.CompletedProcess([], code, out, stderr)


class Output(unittest.TestCase):
    def test_unordered_paths_preserve_multiplicity_and_record_boundaries(self):
        expected = b"./a.rs\n./b.rs\n"
        run.validate("ofd", completed(b"./b.rs\n./a.rs\n"), expected)
        for bad in [
            expected + b"./a.rs\n",
            expected[:-1],
            b"./a.rs\n",
            expected + b"\n",
            expected.replace(b"\n", b"\r\n"),
            b"./a.rs\n./a.rs\n",
        ]:
            with self.subTest(out=bad), self.assertRaises(ValueError):
                run.validate("ofd", completed(bad), expected)

    def test_order_status_and_stderr_are_checked(self):
        expected = b"true\nnull\n"
        for result in [
            completed(b"null\ntrue\n"),
            completed(expected, 1),
            completed(expected, -11),
            completed(expected, 0, b"warning"),
        ]:
            with self.subTest(result=result), self.assertRaises(ValueError):
                run.validate("ojq", result, expected)

    def test_generated_answers(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(run, "ROWS", 1001),
            patch.object(run, "TREE_SIDE", 8),
            patch.object(run.subprocess, "run"),
        ):
            root = Path(tmp)
            inputs, expected = run.fixtures(root)
            self.assertEqual(inputs["tree"]["files"], 64)
            tree = root / "tree"
            matches = sorted(f"./{p.relative_to(tree)}\n" for p in tree.rglob("*.rs"))
            self.assertEqual(expected["ofd"], "".join(matches).encode())
            retained = [
                tree,
                *(p for p in tree.rglob("*") if p.suffix not in (".rs", ".rb")),
            ]
            blocks = sum(p.stat().st_blocks for p in retained)
            self.assertEqual(expected["odu"], f"{(blocks + 1) // 2}\t.\n".encode())
            self.assertEqual(expected["ogrep"], b"2\n")
            self.assertEqual((root / "source").read_bytes().count(b"needle"), 2)
            total = sum(
                int(line.split()[2])
                for line in (root / "table").read_bytes().splitlines()
            )
            self.assertEqual(expected["oawk"], f"{total}\n".encode())
            events = [
                json.loads(line)["ok"]
                for line in (root / "events").read_bytes().splitlines()
            ]
            self.assertEqual(
                events, [json.loads(line) for line in expected["ojq"].splitlines()]
            )


class Study(unittest.TestCase):
    def test_full_adjacent_pairs_in_each_round(self):
        rows = {
            name: {"native": native, "blood": "bdu" if name == "odu" else None}
            for name, (native, _, _) in run.CASES.items()
        }
        schedule = run.schedule(rows, 33)
        self.assertEqual(schedule, run.schedule(dict(reversed(rows.items())), 33))
        self.assertEqual(len(schedule), 33)
        for name, row in rows.items():
            first = set()
            for jobs in schedule:
                self.assertEqual(len(jobs), 16)
                before, after = (
                    jobs.index(f"{name}/before"),
                    jobs.index(f"{name}/after"),
                )
                self.assertEqual(abs(before - after), 1)
                first.add(before < after)
                self.assertIn(f"{name}/{row['native']}", jobs)
                self.assertIn("odu/bdu", jobs)
            self.assertEqual(first, {True, False})

    def test_only_pinned_equivalent_blood_qualifies(self):
        revisions = {"before": "abc", "after": "def"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for side in run.SIDES:
                (root / side).mkdir()
                (root / side / "oawk").write_bytes(b"Oil")
            (root / "awk").write_bytes(b"native")
            (root / "bawk").write_bytes(b"Blood")
            digest = run.selfhost.sha(b"Blood")
            for pin, output, accepted in [
                ("bad", b"20\n", False),
                (digest, b"0\n", False),
                (digest, b"20\n", True),
            ]:
                with (
                    self.subTest(hash=pin, out=output),
                    patch.object(
                        run.shutil, "which", side_effect=[root / "awk", root / "bawk"]
                    ),
                    patch.object(
                        run.subprocess, "check_output", return_value="tool version"
                    ),
                    patch.object(
                        run, "invoke", return_value=(1, completed(output))
                    ) as probe,
                ):
                    row, commands = run.participants(
                        root, "oawk", revisions, b"20\n", None, {"bawk": pin}
                    )
                    self.assertEqual(probe.call_count, int(pin == digest))
                    self.assertEqual("bawk" in commands, accepted)
                    self.assertEqual("bawk" in row["tools"], accepted)
                    self.assertEqual(row["blood"], "bawk" if accepted else None)
                    self.assertEqual(row["blood_skip"] is None, accepted)

    def test_warmups_separate_and_every_timed_run_checked(self):
        def participants(work, name, *_):
            native = run.CASES[name][0]
            labels = [*run.SIDES, native]
            tools = {label: {"samples_ns": [], "warmups_ns": []} for label in labels}
            return {"native": native, "blood": None, "tools": tools}, dict(
                zip(labels, labels)
            )

        expected = dict.fromkeys(run.CASES, b"ok\n")
        calls = []

        def invoke(work, name, label):
            calls.append(label)
            return len(calls) * 1000, completed(expected[name])

        with (
            patch.object(run, "fixtures", return_value=({}, expected)),
            patch.object(run, "allocated", return_value=expected["odu"]),
            patch.object(run, "participants", participants),
            patch.object(run.selfhost, "host", return_value={}),
            patch.object(run.subprocess, "check_output", return_value="tmpfs"),
            patch.object(run, "invoke", side_effect=invoke) as timed,
        ):
            report = run.measure(Path("."), {}, 3, 0)
            self.assertEqual(len(calls), 75)
            for row in report["results"].values():
                for tool in row["tools"].values():
                    self.assertEqual(len(tool["warmups_ns"]), 2)
                    self.assertEqual(len(tool["samples_ns"]), 3)
                    self.assertLessEqual(max(tool["warmups_ns"]), 30_000)
                    self.assertGreater(min(tool["samples_ns"]), 30_000)
                    self.assertEqual(tool["median_ms"], tool["samples_ns"][1] / 1e6)
            timed.side_effect = [(1, completed(b"ok\n"))] * 74 + [
                (1, completed(b"bad\n"))
            ]
            with self.assertRaisesRegex(ValueError, "round 5"):
                run.measure(Path("."), {}, 3, 0)
