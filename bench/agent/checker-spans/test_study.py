"""Offline tests for input shape, the archived run and the paired analysis."""

import re
import subprocess
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from . import activity, cases, check, run, verify


class Workloads(unittest.TestCase):
    def test_local_writes(self):
        for where in ("near", "far"):
            normalized = set()
            for count in (0, 1, 60):
                case = cases.loans(count, where)
                source = case.files["main.oil"].decode()
                normalized.add(source.replace("borrow", "let   "))
                self.assertEqual(source.count("borrow "), 20 * count)
                self.assertEqual(source.count("verify(slice_get(v"), 20 * 60)
                for write in cases.WRITES:
                    self.assertEqual(source.count(write), 20 * 80)
                addresses = [int(s) for s in re.findall(r"v\d+=packed_slice\((\d+),8\)", source)]
                self.assertEqual(addresses, list(range(12_000_000, 12_000_960, 16)) * 20)
                dest = int(re.search(r"let dst=(\d+);", source)[1])
                self.assertEqual(dest, 12_000_472 if where == "near" else 28_000_472)
                self.assertTrue(all(dest >= base + 8 or dest + 8 <= base for base in addresses))
                self.assertEqual(source.count(f"let idx={dest // 8};"), 20)
                self.assertEqual(source.count(f"let writer=packed_slice({dest},8);"), 20)
            self.assertEqual(len(normalized), 1)

    def test_mutations(self):
        hits = list(cases.overlaps())
        self.assertEqual(len({c.name for c, _ in hits}), 9)
        for case, offset in hits:
            _, slot, op = case.name.split("-")
            source = case.files["main.oil"]
            self.assertEqual(source.count(b"borrow "), 60)
            self.assertTrue(source[offset:].startswith(op.encode() + b"("))
            self.assertIn(f"let dst={12_000_000 + 16 * int(slot)};".encode(), source)

    def test_paired_reduction(self):
        rows = []
        for i in range(64):
            side = "AB"[i % 2]
            rows.append([i, "test", side, side + "ABAAABBB", side, [100] * 9,
                         [75, 1, 999] + [100 + i] * 3 + [102 + i] * 3])
        self.assertEqual(check.distribution(rows, True)["pct"], [-25, -25, -25])
        steady = check.distribution(rows, False)
        self.assertEqual(steady["pct"], [32.5, 24, 41])
        self.assertEqual(steady["launch"], [31.5, 33.5])
        self.assertAlmostEqual(steady["p10_p90"][0], 7.3)
        self.assertAlmostEqual(steady["p10_p90"][1], 57.7)
        halves = check.halves(rows)
        self.assertEqual(halves[0]["steady"], [16.5, 10, 23])
        self.assertEqual(halves[1]["steady"], [48.5, 42, 55])

    def test_compiler_output(self):
        case = cases.loans(60, "near")
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "run") as invoke:
            directory = Path(tmp)
            image = directory / "out"
            image.write_bytes(b"image")
            image.chmod(0o700)
            report = b'{"ok":true}\n'
            counts = b"31 47 0 1 0\n"

            def sample(mode, data, expected):
                invoke.return_value = subprocess.CompletedProcess([], 0, stdout=data, stderr=b"")
                return run.sample(directory, "oil", case, mode, expected, "out", "count")

            with self.assertRaises(ValueError):
                sample("build", counts, b"different")
            with self.assertRaises(ValueError):
                sample("build", b"\n" + counts, b"image")
            self.assertEqual(sample("build", counts, b"image"), [31, 47, 0, 1, 0])
            with self.assertRaises(ValueError):
                sample("check", b"{}\n" + counts, report)
            self.assertEqual(sample("check", report + counts, report), [31, 47, 0, 1, 0])


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = check.cost.read(check.SAVED)
        with tempfile.TemporaryDirectory() as tmp:
            cls.jobs, _, cls.inputs = verify.prepare(Path(tmp))

    def test_results(self):
        report = self.report
        self.assertEqual(report["environment"]["affinity"], [20])
        self.assertIsNotNone(report["counter_sha256"])
        study = check.analyze(report)
        self.assertEqual(len(study), 31)
        self.assertEqual(check.markdown(report, study) + "\n", (run.HERE / "results.md").read_text())
        regressions = {f"check/{where}-{n}" for where in ("near", "far") for n in (1, 60)}
        for phase in ("first", "steady"):
            self.assertEqual({k for k, v in study.items() if v[phase]["regression"]}, regressions)
            self.assertTrue(all(study[k][phase]["slower"] == 64 for k in regressions))
        self.assertTrue(all(v["steady"]["pct"][1] > 0 for v in study.values()))
        evidence = report["evidence"]
        self.assertEqual(evidence["compilers"]["A"], report["seeds"])
        self.assertEqual(evidence["images"]["oil"], report["seeds"])
        self.assertEqual(len(evidence["images"]), 26)
        rejected = set(cases.CHANGED) | {case.name for case, _ in cases.overlaps()}
        self.assertEqual(set(evidence["rejections"]), rejected)
        self.assertTrue(all(f"check/{name}" not in study for name in rejected))
        for where in ("near", "far"):
            for count in (1, 60):
                self.assertEqual(evidence["images"][f"{where}-{count}"], evidence["images"][f"{where}-0"])

    def test_design(self):
        groups = check.validate(self.report, self.jobs, self.inputs)
        for rows in groups.values():
            self.assertEqual([r[0] for r in rows], list(range(64)))
            self.assertEqual(Counter(r[2] + r[3][0] for r in rows), dict(AA=16, AB=16, BA=16, BB=16))
            for row in rows:
                self.assertEqual(Counter(row[3][-6:]), dict(A=3, B=3))

    def test_cpu_window(self):
        stats = activity.summarize(self.report, run.HERE / "cpu.csv")
        self.assertEqual(set(stats), {"cpu4", "cpu20"})
        for sample in stats.values():
            self.assertGreater(sample["seconds"], sample["window_seconds"] - 3)
            self.assertLessEqual(sample["seconds"], sample["window_seconds"])
            self.assertTrue(0 <= sample["busy_pct"] <= 100)

    def test_invalid(self):
        for key, value in [("rows", self.report["rows"][:-1]), ("evidence", {}), ("blocks", []),
                           ("failure", "stopped"), ("inputs", {}), ("revisions", {}), ("shuffle", 42)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.validate(dict(self.report, **{key: value}), self.jobs, self.inputs)
        for field, value in [(0, False), (1, "x"), (2, "x"), (3, "AB"), (4, "x"),
                             (5, [1] * 8), (6, [True] * 9), (7, [1] * 4), (8, [0] * 5)]:
            rows = self.report["rows"].copy()
            rows[0] = rows[0].copy()
            rows[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                check.validate(dict(self.report, rows=rows), self.jobs, self.inputs)


if __name__ == "__main__":
    unittest.main()
