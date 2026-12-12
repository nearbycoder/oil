"""Offline integrity checks for the recorded follow-up."""

import unittest
from copy import deepcopy

from . import check, run


class Followup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reports = [check.cost.read(path) for path in check.SAVED]

    def test_evidence(self):
        studies = []
        for r, pair, shuffle in zip(self.reports, ("reproduce", "fix", "fix", "net"),
                                    (29137, 29137, 29138, 29138), strict=True):
            self.assertEqual((r["pair"], r["shuffle"]), (pair, shuffle))
            self.assertEqual(r["environment"]["affinity"], [8])
            self.assertIsNotNone(r["counter_sha256"])
            results = check.analyze(r)
            studies.append((" → ".join(r["sides"]), shuffle, results))
            for job, result in results.items():
                self.assertEqual(result["steady"]["regression"], pair == "reproduce")
                if job.startswith("mixed/"):
                    self.assertEqual(r["outputs"][job], self.reports[0]["outputs"][job])
                    self.assertEqual(result["steady"]["slower"], 64 if pair == "reproduce" else 0)
        self.assertEqual(check.markdown(studies) + "\n", (run.HERE / "results.md").read_text())

    def test_sources(self):
        r = self.reports[1]
        for side in run.BLOBS:
            self.assertEqual(r["compilers"][side]["source"], run.identity(run.source(side)))
        for target in run.guard.TARGETS:
            self.assertEqual(r["outputs"]["oil/" + target], r["compilers"]["base"][target])
            self.assertEqual(r["outputs"]["ordered/" + target], r["outputs"]["mixed/" + target])
        cases = {c.name: c for c in run.cases("fix")}
        self.assertEqual(cases["mixed"].stdout, cases["dense"].stdout)
        self.assertEqual(sum(f.count(b"apply(identity,") for f in cases["dense"].files.values()), 768)

    def test_invalid(self):
        report = self.reports[0]
        for key, value in [("rows", report["rows"][:-1]), ("outputs", {}), ("compilers", {}),
                           ("inputs", {}), ("sides", ["base", "prior"]), ("failure", "aborted")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.analyze(dict(report, **{key: value}))
        for column, value in [(2, "X"), (3, "AB"), (5, [1] * 8), (8, [True] * 5)]:
            invalid = deepcopy(report)
            invalid["rows"][0][column] = value
            with self.subTest(column=column), self.assertRaises(ValueError):
                check.analyze(invalid)
