"""Offline schedule, estimator, output and archive checks."""

import tempfile
import unittest
from collections import Counter
from pathlib import Path

from bench.selfhost import sha
from . import check, run, verify


class Method(unittest.TestCase):
    def test_quantiles_and_intervals(self):
        for n, individual, simultaneous in [(64, [24, 41], [17, 48]), (32, [10, 23], [6, 27])]:
            # A first gives i percent, B first gives i+2. Their median is
            # i+1, regardless of the extreme warmups or first launch.
            rows = []
            for i in range(n):
                side = "AB"[i % 2]
                rows.append([i, "job", side, side + "BBAAABBB", side, [100] * 9,
                             [75, 1, 999] + [100+i] * 3 + [102+i] * 3])
            self.assertEqual(check.timing(rows, True, 248)["pct"], [-25] * 3)
            steady = check.timing(rows, False, 248)
            self.assertEqual(steady["pct"], [(n+1)/2, *individual])
            self.assertEqual(steady["simultaneous"], simultaneous)
            self.assertEqual(steady["launch"], [(n-1)/2, (n+3)/2])
            self.assertAlmostEqual(steady["p10_p90"][0], 1 + (n-1)*0.1)
            self.assertAlmostEqual(steady["p10_p90"][1], 1 + (n-1)*0.9)
            self.assertEqual(steady["process_ms"][1]["maximum"], (101+n)/1e6)
            self.assertEqual(steady["slower"], n)

    def test_regression_before_rounding(self):
        for current, regression in [(105000, False), (105001, True)]:
            rows = [[i, "job", s, s + "ABABABAB", s, [100000] * 9, [current] * 9]
                    for i, s in enumerate("AB"*16)]
            self.assertEqual(check.timing(rows, False, 248)["regression"], regression)

    def test_independent_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for side in verify.REVISIONS:
                (root / side).mkdir()
                (root / side / verify.X64).write_bytes(side.encode())
            rows = run.schedule(["job"], "repeat")
            paths = run.copies(root, rows)
            inodes = set()
            for row, pair in zip(rows, paths, strict=True):
                base, _ = row[1].split("/")
                self.assertEqual(pair["A"].read_bytes(), base.encode())
                self.assertEqual(pair["B"].read_bytes(), b"current")
                for path in pair.values():
                    self.assertNotIn(path.stat().st_ino, inodes)
                    inodes.add(path.stat().st_ino)
            self.assertEqual(len(inodes), 128)


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reports, cls.studies = check.load(run.HERE)
        cls.jobs, cls.inputs, cls.expected = check.archived_design(cls.reports["main"])

    def test_tables(self):
        tables = check.markdown(self.reports, self.studies)
        self.assertEqual(tables + "\n", (run.HERE / "results.md").read_text())
        files = [*check.FILES.values(), "results.md"]
        sums = "".join(f"{sha((run.HERE / p).read_bytes())}  {p}\n" for p in files)
        self.assertEqual(sums, (run.HERE / "SHA256SUMS").read_text())

    def test_findings(self):
        readme = (run.HERE / "README.md").read_text()
        for where in ("near", "far"):
            for count in (0, 1, 60):
                job = f"check/{where}-{count}"
                values = [check.previous.interval(study[f"{base}/{job}"]["steady"]["pct"])
                          for base in run.BASELINES for study in self.studies.values()]
                self.assertIn(f"| {where.title()}, {count} | " + " | ".join(values) + " |", readme)
        live = {f"check/{where}-{count}" for where in ("near", "far") for count in (1, 60)}
        for name, study in self.studies.items():
            for phase in ("first", "steady"):
                flagged = {k for k, row in study.items() if row[phase]["regression"]}
                self.assertEqual(flagged, {"early/" + job for job in live})
                for job in live:
                    self.assertLess(study["previous/" + job][phase]["simultaneous"][1], 0)
                    self.assertGreater(study["early/" + job][phase]["simultaneous"][0], 5)
            for job in live:
                self.assertEqual(study["previous/" + job]["steady"]["slower"], 0)
                self.assertEqual(study["early/" + job]["steady"]["slower"], self.reports[name]["copies"])
            self.assertTrue(all(study["early/" + job]["steady"]["pct"][1] > 0 for job in self.jobs))

    def test_parity(self):
        old = verify.reference()
        self.assertEqual(len(self.jobs), 31)
        self.assertEqual(set(self.jobs), {row[1] for row in old["rows"]})
        self.assertEqual(self.inputs["inputs"], old["inputs"])
        for report in self.reports.values():
            self.assertEqual(report["environment"]["affinity"], [20])
            self.assertIsNotNone(report["counter_sha256"])
            self.assertEqual(report["retries"], 0)
            self.assertEqual(report["discarded"], 0)
            evidence = report["evidence"]
            for key in ("checks", "images", "rejections"):
                self.assertEqual(evidence[key], old["evidence"][key])
            self.assertEqual(len(evidence["images"]), 26)
            self.assertEqual(len(evidence["rejections"]), 12)
            for name in evidence["rejections"]:
                self.assertNotIn(f"check/{name}", self.jobs)
            self.assertEqual(report["seeds"]["previous"], report["seeds"]["current"])
            for target in verify.guard.TARGETS:
                self.assertEqual(len({v[target]["sha256"] for v in evidence["compilers"].values()}), 3)

    def test_balance(self):
        for name, report in self.reports.items():
            groups = check.validate(report, name, self.jobs, self.inputs, self.expected)
            n = report["copies"]
            self.assertEqual(len(groups), 62)
            for rows in groups.values():
                self.assertEqual([r[0] for r in rows], list(range(n)))
                self.assertEqual(Counter(r[2] + r[3][0] for r in rows),
                                 {order: n//4 for order in ("AA", "AB", "BA", "BB")})
                for row in rows:
                    self.assertEqual(Counter(row[3][-6:]), dict(A=3, B=3))
            for cpu in report["end"]["cpu"]:
                self.assertTrue(0 <= check.busy(report["blocks"][0], report["end"], cpu) <= 100)

    def test_invalid(self):
        report = self.reports["repeat"]
        with self.assertRaises(ValueError):
            check.archived_design(report | {"seeds": {}})

        def reject(**changes):
            with self.assertRaises(ValueError):
                check.validate(report | changes, "repeat", self.jobs, self.inputs, self.expected)

        for key, value in [("rows", report["rows"][:-1]), ("evidence", {}), ("blocks", []),
                           ("failure", "stopped"), ("inputs", {}), ("revisions", {}), ("shuffle", 42),
                           ("retries", 1), ("discarded", 1), ("sources", {}), ("counter_sha256", "wrong"),
                           ("environment", report["environment"] | {"affinity": [4, 20]})]:
            with self.subTest(key=key):
                reject(**{key: value})
        for field, value in [(0, False), (1, "x"), (2, "x"), (3, "AB"), (4, "x"),
                             (5, [1] * 8), (6, [True] * 9), (7, [1] * 4), (8, [0] * 5),
                             (5, [10**15] * 9)]:
            rows = report["rows"].copy()
            rows[0] = rows[0].copy()
            rows[0][field] = value
            with self.subTest(field=field):
                reject(rows=rows)


if __name__ == "__main__":
    unittest.main()
