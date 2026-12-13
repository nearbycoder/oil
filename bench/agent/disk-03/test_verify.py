"""Offline checks for the disk study, including small real hard-link fixtures."""

from copy import deepcopy
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import fixtures, run, verify


class FixtureTests(unittest.TestCase):
    def test_links_preserve_paths_and_bytes(self):
        mini = {"shallow": (4, 128, 1, 1), "linked": (4, 128, 1, 4)}
        with patch.dict(fixtures.SHAPES, mini), TemporaryDirectory() as base:
            trees = {}
            for shape in mini:
                root = Path(base) / shape
                root.mkdir()
                fixtures.create(root, shape)
                trees[shape] = fixtures.inspect(root, shape)
            flat, linked = trees.values()
            self.assertEqual(flat["contents_sha256"], linked["contents_sha256"])
            self.assertEqual(linked["inodes"] * 4, flat["inodes"])
            self.assertEqual(fixtures.oracle(flat)["-sbl"], fixtures.oracle(linked)["-sbl"])
            # Break one link while preserving its name, length and data.
            alias = root / "pkg001" / fixtures.filename(1, 1)
            data = alias.read_bytes()
            alias.unlink()
            alias.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "metadata"):
                fixtures.inspect(root, "linked")

    def test_blocks_round_once_and_directories_count_once(self):
        tree = dict(links=4, unique_bytes=7, file_blocks=3, directory_blocks=1)
        self.assertEqual(fixtures.oracle(tree), {
            "-skl": "7\t.\n", "-sbl": "28\t.\n", "-sk": "2\t.\n", "-sb": "7\t.\n",
        })

    def test_limits_before_creation(self):
        info = dict(filesystem="tmpfs", free_bytes=8 << 30, available_memory=8 << 30, free_inodes=1_100_000)
        fixtures.budget(info, "million")
        for change in (dict(free_bytes=1 << 30), dict(available_memory=1 << 30),
                       dict(free_inodes=1_099_999), dict(filesystem="btrfs")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                fixtures.budget(dict(info, **change), "million")

    def test_meter_and_direct_fail_closed(self):
        expected = "7\t.\n"
        for timed in (False, True):
            stderr = b"3.1234 3.0110 524\n" if timed else b""
            ok = CompletedProcess([], 0, expected.encode(), stderr)
            with patch.object(run.subprocess, "run", return_value=ok):
                result = run.invoke(Path(), Path(), "O", "-skl", expected, timed)
                self.assertEqual(result[-3:], [0, expected, 0])
                if timed:
                    self.assertEqual(result[:3], [3123400, 3011000, 524])
            for bad in (CompletedProcess([], 1, ok.stdout, stderr),
                        CompletedProcess([], 0, ok.stdout[:-1], stderr),
                        CompletedProcess([], 0, ok.stdout, b"warning\n" + stderr)):
                with patch.object(run.subprocess, "run", return_value=bad), self.assertRaises(ValueError):
                    run.invoke(Path(), Path(), "O", "-skl", expected, timed)


class PairTests(unittest.TestCase):
    def test_schedule(self):
        flags = ["-skl", "-sbl", "-sk", "-sb"]
        schedule = list(run.schedule(73547, flags, 36))
        self.assertEqual(len(schedule), 38)
        for flag in flags:
            orders = [dict(row)[flag] for row in schedule]
            self.assertEqual(orders[0], orders[1][::-1])
            for i in range(2, 38, 6):
                self.assertCountEqual(orders[i:i + 6], run.lab.ORDERS)

    def test_first_overlaps_earlier(self):
        trials = []
        for order in run.lab.ORDERS * 6:
            # Oil loses by 120 in first place, by 40 when NOB, otherwise wins by 70.
            gap = 120 if order[0] == "O" else 40 if order == "NOB" else -70
            trials.append({s: [100 + (gap if s == "O" else 0)] for s in order})
        groups = verify.split(trials, "B")
        self.assertEqual(groups["first"]["losses"], 12)
        self.assertEqual(groups["earlier"]["losses"], 18)
        self.assertEqual(groups["later"]["wins"], 18)
        self.assertEqual(groups["balanced"]["gap"], -15)
        self.assertEqual(groups["balanced"]["blocks"], [25, 25])
        self.assertEqual(verify.release.verdict(groups["balanced"]["interval"]), "inconclusive")
        for interval in ([-1, 0], [0, 1], [0, 0]):
            self.assertEqual(verify.release.verdict(interval), "inconclusive")


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = verify.read(verify.HERE / "raw.json")
        cls.job = next(run.jobs())

    def test_published_results(self):
        verify.verify()
        cases = verify.audit(self.data)
        self.assertEqual(len(cases), 14)
        self.assertEqual(len(list(verify.comparisons(cases))), 288)
        self.assertEqual(sum(len(trials) for modes in cases.values() for trials in modes.values()), 3888)

    def test_wrong_image_or_flags(self):
        for change in ("compiler", "args", "image", "check"):
            header = deepcopy({k: v for k, v in self.data.items() if k != "runs"})
            header["builds"]["odu"][change] = None
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify.check_header(header)

    def test_order_swapped_in_balanced_block(self):
        record = deepcopy(self.data["runs"][0])
        # Swap two complete triples of the same mode. Overall balance is unchanged.
        a, b = [[t for t in row[2] if t[0] == "-skl"][0] for row in record["samples"][2:4]]
        a[:], b[:] = b[:], a[:]
        with self.assertRaisesRegex(ValueError, "seeded trial order"):
            verify.check_rounds(record, self.job, 0)

    def test_timing_and_parity_corruption(self):
        for row in (0, 2):  # Warmup and measured.
            for column, bad in enumerate((1, 123, -1, False, "0\t.\n", 1)):
                record = deepcopy(self.data["runs"][0])
                record["samples"][row][2][0][2][column] = bad
                with self.subTest(row=row, column=column), self.assertRaises(ValueError):
                    verify.check_rounds(record, self.job, 0)

    def test_failed_checks_and_incomplete_records(self):
        for key in ("preflight", "postflight", "final", "tree", "commands", "truncated", "clock"):
            record = deepcopy(self.data["runs"][0])
            if key == "truncated":
                record["samples"].pop()
            elif key == "clock":
                record["samples"][1][0] = record["samples"][0][0] + 100
            elif key in ("preflight", "postflight"):
                record[key]["-skl"]["D"][0] = 1
            elif key == "commands":
                record[key]["-skl"]["B"].remove("-j")
            else:
                record[key]["directory_blocks"] += 2
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify.check_rounds(record, self.job, 0)


if __name__ == "__main__":
    unittest.main()
