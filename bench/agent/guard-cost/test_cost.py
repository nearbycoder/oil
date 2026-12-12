"""Offline checks. No compiler execution, emulator or performance counters."""

import tempfile
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path

from . import check, run, step


class GuardCost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reports = [check.read(path) for path in check.SAVED]
        with tempfile.TemporaryDirectory() as tmp:
            cls.jobs, cls.inputs = run.prepare(Path(tmp))

    def test_archive(self):
        studies = []
        for report, seed in zip(self.reports, run.SHUFFLES, strict=True):
            self.assertEqual(report["shuffle"], seed)
            self.assertEqual(report["environment"]["affinity"], [8])
            self.assertIsNotNone(report["counter_sha256"])
            study = check.analyze(report)
            for phase in ("first", "steady"):
                self.assertEqual({k for k, v in study[phase].items() if v["regression"]},
                                 {"mixed/linux-x64", "mixed/linux-arm64"})
            studies.append((str(seed), study))
        self.assertEqual(check.markdown(studies) + "\n", (run.HERE / "results.md").read_text())

    def test_copy_balance(self):
        for report in self.reports:
            rows = report["rows"]
            for job in self.jobs:
                group = [r for r in rows if r[1] == job]
                self.assertEqual([r[0] for r in group], list(range(64)))
                self.assertEqual(Counter(r[2] + r[3][0] for r in group),
                                 {"AA": 16, "AB": 16, "BA": 16, "BB": 16})
                for row in group:
                    self.assertEqual(Counter(row[3][-6:]), {"A": 3, "B": 3})

    def test_controls(self):
        mixed, direct, ordered = (run.project(name) for name in ("mixed", "direct", "ordered"))
        self.assertEqual(mixed.files, ordered.files)
        self.assertNotEqual(list(mixed.files), list(ordered.files))
        self.assertEqual(mixed.stdout, direct.stdout)
        self.assertEqual(len(mixed.stdout.splitlines()), 769)
        self.assertEqual([k for k in mixed.files if mixed.files[k] != direct.files[k]],
                         ["types.oil", "main.oil"])
        for target in run.TARGETS:
            outputs = self.reports[0]["outputs"]
            self.assertEqual(outputs["mixed/" + target], outputs["ordered/" + target])
            self.assertEqual(outputs["oil/" + target], self.inputs["compilers"][run.NEW][target])

    def test_bad_rows(self):
        for field, value in [(0, False), (1, "other"), (2, "X"), (3, "A" * 9), (4, "X"),
                             (5, [0] * 9), (6, [1] * 8), (7, [1] * 4), (8, [True] * 5)]:
            with self.subTest(field=field):
                report = deepcopy(self.reports[0])
                report["rows"][0][field] = value
                with self.assertRaises(ValueError):
                    check.validate(report, self.jobs, self.inputs)
        for key in ("outputs", "inputs", "compilers"):
            with self.assertRaises(ValueError):
                check.validate(dict(self.reports[0], **{key: {}}), self.jobs, self.inputs)
        with self.assertRaises(ValueError):
            check.validate(dict(self.reports[0], rows=self.reports[0]["rows"][:-1]),
                           self.jobs, self.inputs)

    def test_paired_estimates(self):
        # Distinct first pair, very slow warmups, then six pairs per file.
        # Flattening the launches would give different interval endpoints.
        rows = []
        for i in range(64):
            first = "AB"[i % 2]
            rows.append([i, "job", first, first + "ABAAABBB", first,
                         [100, 100, 100] + [100] * 6,
                         [80, 900, 900] + [100 + i] * 3 + [102 + i] * 3])
        self.assertEqual(check.timing(rows, True)["pct"], [-20, -20, -20])
        steady = check.timing(rows, False)
        self.assertEqual(steady["pct"], [32.5, 24, 41])
        self.assertEqual(steady["launch"], [31.5, 33.5])
        self.assertEqual(steady["write"], [32, 33])

    def test_step(self):
        data = check.read(run.HERE / "step.json")
        self.assertEqual(data["first"], step.ORDER)
        for side, revision in zip("AB", step.REVISIONS, strict=True):
            self.assertEqual(data["stages"][side]["revision"], revision)
            for name in step.JOBS:
                self.assertEqual(len(data["instructions"][name][side]), len(step.ORDER))
        self.assertEqual(step.changes(data),
                         {"mixed": 7247143.5, "direct": 4608.5, "ordered": 0, "oil": 16598})
