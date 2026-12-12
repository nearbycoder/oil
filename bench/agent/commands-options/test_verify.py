"""Offline tests of identities, launch schedules, statistics and failure paths."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from bench import gaps
from . import collect, inside, verify


class Evidence(TestCase):
    def setUp(self):
        self.records = verify.read(collect.HERE)

    def test_tables_and_independent_pairing(self):
        self.assertEqual("\n".join(verify.markdown(self.records)) + "\n",
                         (collect.HERE / "results.md").read_text())
        for record in self.records:
            for task in collect.CASES:
                rows = [trial for row in record["rounds"][2:] for trial in row["trials"]
                        if trial[0] == task]
                self.assertEqual(len(rows), 36)
                for side in "BN":
                    oil = [t[2 + t[1].index("O")] for t in rows]
                    peer = [t[2 + t[1].index(side)] for t in rows]
                    # Convert to milliseconds before applying the original suite's analysis.
                    ref = gaps.paired_wall([[x[0] / 1e6] for x in oil], [[x[0] / 1e6] for x in peer])
                    result = verify.paired([dict(zip(t[1], t[2:], strict=True)) for t in rows], side)
                    for key in ("wins", "ties", "losses"):
                        self.assertEqual(result[key], ref[key])
                    self.assertAlmostEqual(result["gap"] / 1e6, ref["median_ms"])
                    for actual, expected in zip(result["interval"], ref["interval_95_ms"], strict=True):
                        self.assertAlmostEqual(actual / 1e6, expected)

    def test_reject_shared_changes(self):
        for path, value in [
            (("plan", "images", "ogrep", "bytes"), 1),
            (("plan", "images", "bawk", "sha256"), "0" * 64),
            (("plan", "images", "jq", "sha256"), "f" * 64),
            (("plan", "build", "stage1_and_rebuild", "bytes"), 299273),
            (("plan", "sources", "odu", 0, 0), "different.oil"),
            (("plan", "inputs", "tree", "files"), 1),
            (("plan", "cases", "filter", "commands", "N", 1), "-F:"),
            (("preflight", "compare", "B"), "bad"),
            (("postflight", "allfiles", "O"), "bad"),
            (("affinity",), [25]),
        ]:
            with self.subTest(path=path):
                records = verify.read(collect.HERE)
                for entry in records:
                    for key in path[:-1]:
                        entry = entry[key]
                    entry[path[-1]] = value
                with self.assertRaises(ValueError):
                    verify.verify(records)

    def test_reject_unverified_local_image_before_use(self):
        plan = self.records[0]["plan"]
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "bgrep").write_bytes(bytes(plan["images"]["bgrep"]["bytes"]))
            lab = directory / "lab"
            lab.mkdir()
            with self.assertRaisesRegex(ValueError, "bgrep"):
                collect.stage_peers(lab, directory, plan)
            self.assertFalse(list(lab.iterdir()))

    def test_reject_missing_round_or_member_and_wrong_order(self):
        for i in (0, 2, 37):
            for change in ("round", "member", "order"):
                with self.subTest(i=i, change=change):
                    record = verify.read(collect.HERE)[0]
                    rows = record["rounds"]
                    first = rows[i]["trials"][0]
                    if change == "round":
                        rows.pop(i)
                    elif change == "member":
                        first.pop()
                    else:
                        first[1] = first[1][::-1]
                    with self.assertRaises(ValueError):
                        verify.check_rounds(record, record["seed"])

    def test_reject_clock_and_meter_errors(self):
        for path, value in [
            (("rounds", 0, "loadavg", 0), True),
            (("rounds", 3, "trials", 0, 2, 0), 1),
            (("rounds", 0, "trials", 1, 3, 1), 0),
            (("rounds", 2, "trials", 0, 4, 2), False),
            (("end", "unix_ns"), 1),
        ]:
            with self.subTest(path=path):
                records = verify.read(collect.HERE)
                entry = records[0]
                for key in path[:-1]:
                    entry = entry[key]
                entry[path[-1]] = value
                with self.assertRaises(ValueError):
                    verify.verify(records)
        self.records[1]["rounds"][0]["unix_ns"] = self.records[0]["end"]["unix_ns"]
        with self.assertRaisesRegex(ValueError, "overlapping"):
            verify.verify(self.records)

    def test_listing_and_json_rules(self):
        self.assertEqual(inside.normalize("find", b"b\na\na\n"), b"a\na\nb\n")
        self.assertEqual(inside.normalize("project", b"b\na\n"), b"b\na\n")
        with self.assertRaises(ValueError):
            inside.normalize("allfiles", b"a\nb")
        with self.assertRaises(ValueError):
            json.loads('{"seed": 1, "seed": 2}', object_pairs_hook=verify.compare.unique_keys)
