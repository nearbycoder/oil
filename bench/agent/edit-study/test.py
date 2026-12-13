"""Synthetic controls for the edit study. No private data or model calls."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import itertools
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study as s


def digest(value):
    return s.sha(str(value).encode())


def synthetic_binding(study_pin, plan):
    agents = {a: dict(operator="operator-" + a, modelSha256=digest(a+"model"),
                      runnerSha256=digest(a+"runner"), settingsSha256=digest(a+"settings"))
              for a in plan["agents"]}
    base = plan["baseline"]
    workflows = {"baseline": dict(revision=base["revision"], seedSha256=base["seedSha256"],
                                  workflowSha256=digest("base")),
                 "candidate": dict(revision="c"*40, seedSha256=digest("compiler"),
                                   workflowSha256=digest("candidate"))}
    return dict(schema="oil.edit.binding.v1", studySha256=study_pin, approvedUtc="2030-01-01T00:00:00Z",
                reviewer="synthetic-review", observer="synthetic-observer",
                reviewSha256=digest("review"), isolationSha256=digest("isolation"),
                harnessSha256=digest("harness"), agents=agents, conditions=workflows,
                attest=dict(recordedBeforeCollection=True, noPilotReuse=True, exposureReviewed=True,
                            withheld=True, independentConfigurations=True, controlsVerified=True,
                            authorized=True))


def fake_cases():
    return {case: dict(status=0, stdoutHex="00", stderrHex="") for case in s.CASES}


def sample(slot):
    run, _, _, _, condition = slot
    obs = dict(snapshotSha256=digest("snapshot"+run), gate="observed", outputs=fake_cases())
    return dict(run=run, status="submitted", logSha256=digest(run), first=deepcopy(obs), final=obs,
                elapsedMs=1234, edits=1, toolCalls=4, inputTokens=90 if condition == "baseline" else 60,
                outputTokens=10)


class Study(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pin, cls.plan, cls.tasks, cls.roster = s.verify()

    def setUp(self):
        self.bound = synthetic_binding(self.pin, self.plan)
        self.binding_pin = s.sha(s.canonical(self.bound))
        self.rows = [sample(slot) for slot in self.roster]
        self.data = dict(schema="oil.edit.evidence.v1", bindingSha256=self.binding_pin,
                         reviewer=self.bound["reviewer"], reviewSha256=digest("approval"),
                         archiveSha256=digest("archive"), observationsSha256=digest("outputs"),
                         collectionStartUtc="2030-01-02T00:00:00Z", fullRosterAudited=True,
                         attempts=self.rows)

    def audit(self):
        return s.audit(self.data, self.bound, self.binding_pin, self.plan, self.roster,
                       {t: fake_cases() for t in self.tasks})

    def test_public_contract(self):
        self.assertEqual(len(self.roster), 384)
        self.assertEqual(len(self.tasks), 32)
        self.assertEqual(sum(t["group"] == "common" for t in self.tasks.values()), 30)
        self.assertEqual(len({r[0] for r in self.roster}), 384)
        self.assertEqual({tuple(r[1:]) for r in self.roster},
                         set(itertools.product(self.tasks, "ab", (1, 2, 3), ("baseline", "candidate"))))
        for task in self.tasks:
            self.assertEqual(sum(r[1] == task and r[-1] == "baseline"
                                 for r in self.roster[::2]), 3)
        with self.assertRaises(ValueError):
            s.verify(digest("wrong"))

    def test_independence(self):
        s.binding(self.bound, self.pin, self.plan)
        for key in ("operator", "runnerSha256", "settingsSha256", "modelSha256"):
            obj = deepcopy(self.bound)
            obj["agents"]["a"][key] = obj["agents"]["b"][key]
            with self.assertRaises(ValueError):
                s.binding(obj, self.pin, self.plan)
        self.bound["conditions"]["baseline"]["revision"] = "d"*40
        with self.assertRaises(ValueError):
            s.binding(self.bound, self.pin, self.plan)

    def test_attestations(self):
        for claim in self.bound["attest"]:
            obj = deepcopy(self.bound)
            obj["attest"][claim] = 1
            with self.assertRaises(ValueError):
                s.binding(obj, self.pin, self.plan)
        self.data["collectionStartUtc"] = self.bound["approvedUtc"]
        with self.assertRaises(ValueError):
            self.audit()

    def test_complete_roster_required(self):
        self.rows.reverse()
        with self.assertRaises(ValueError):
            self.audit()
        self.rows.reverse()
        self.rows[4]["logSha256"] = self.rows[1]["logSha256"]
        with self.assertRaises(ValueError):
            self.audit()
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.audit()

    def test_bad_evidence(self):
        for changes in ({"status": "refused"}, {"status": "edited"}, {"elapsedMs": -1},
                        {"inputTokens": True}, {"edits": 0}, {"edits": 1.5}, {"extra": 1}):
            self.rows[0] = dict(sample(self.roster[0]), **changes)
            with self.assertRaises(ValueError):
                self.audit()
        with self.assertRaises(ValueError):
            s.decode(b'{"run":"a","run":"b"}')

    def test_behavior_and_gates(self):
        for row in self.rows[:6]:
            row["edits"] = 2
            row["first"]["snapshotSha256"] = digest("before" + row["run"])
        self.rows[0]["first"]["outputs"]["independent"]["stdoutHex"] = "01"
        self.rows[1]["final"]["outputs"].pop("independent")
        self.rows[2]["final"]["outputs"]["legacy"]["status"] = 1
        self.rows[3]["final"]["outputs"]["legacy"]["stderrHex"] = "ff"
        self.rows[4]["final"] = None
        self.rows[5]["final"].update(gate="check", outputs={})
        actual = self.audit()
        self.assertFalse(actual[0]["firstPass"])
        self.assertTrue(actual[0]["verified"])
        self.assertTrue(all(r["firstPass"] and not r["verified"] for r in actual[1:6]))
        self.rows[5]["final"]["outputs"] = fake_cases()
        with self.assertRaises(ValueError):
            self.audit()

    def test_snapshot_and_receipt(self):
        self.rows[0]["final"]["outputs"].pop("independent")
        with self.assertRaises(ValueError):
            self.audit()
        self.rows[0]["final"]["snapshotSha256"] = digest("other")
        with self.assertRaises(ValueError):
            self.audit()
        self.rows[0]["edits"] = 2
        self.audit()
        self.data["bindingSha256"] = digest("another binding")
        with self.assertRaises(ValueError):
            self.audit()

    def test_all_failures_charged(self):
        for i, status in enumerate(s.STATUSES[1:]):
            self.rows[i].update(status=status, first=None, final=None)
        n = len(s.STATUSES)
        batch = self.audit()[:n]
        totals = s.summary(batch)
        self.assertEqual(totals["attempts"], n)
        self.assertEqual(totals["verified"], 1)
        self.assertEqual(totals["tokensPerVerified"],
                         dict(numerator=sum(r["totalTokens"] for r in batch), denominator=1))
        self.assertIsNone(s.summary(batch[:-1])["tokensPerVerified"])

    def test_overruns(self):
        for row, (metric, limit) in zip(self.rows, self.plan["budget"].items()):
            row["inputTokens" if metric == "totalTokens" else metric] = limit+1
        batch = self.audit()[:len(self.plan["budget"])]
        self.assertTrue(all(r["overBudget"] and not r["verified"] for r in batch))
        self.assertGreater(s.summary(batch)["usage"]["totalTokens"]["observedTotal"], 96000)

    def test_missing_usage(self):
        self.rows[0].update(status="timeout", first=None, final=None, outputTokens=None)
        pair = self.audit()[:2]
        totals = s.summary(pair)
        known = pair[0]["inputTokens"] + pair[1]["totalTokens"]
        self.assertEqual(totals["measuredTokensPerVerified"], dict(numerator=known, denominator=1))
        self.assertIsNone(totals["tokensPerVerified"])
        self.assertEqual(totals["usage"]["totalTokens"], dict(observedTotal=known, missing=1))
        result = s.report(self.audit(), self.plan)["strata"]["common"]["comparison"]
        self.assertEqual(result["decision"], "inconclusive")
        self.assertIsNone(result["costRatio"])

    def test_separate_groups(self):
        for row, slot in zip(self.rows, self.roster):
            if self.tasks[slot[1]]["group"] == "new":
                row.update(status="missing", first=None, final=None)
        groups = s.report(self.audit(), self.plan)["strata"]
        self.assertEqual(groups["common"]["totals"]["baseline"]["verified"], 180)
        self.assertEqual(groups["common"]["firstTrial"]["candidate"]["attempts"], 60)
        self.assertEqual(groups["new"]["totals"]["candidate"]["attempts"], 12)
        self.assertNotIn("comparison", groups["new"])
        comparison = groups["common"]["comparison"]
        self.assertEqual(comparison["decision"], "meetsTarget")
        self.assertEqual(comparison["completionInterval"], [0, 0])
        self.assertEqual(comparison["costRatioInterval"], [0.7, 0.7])

    def test_paired_uncertainty(self):
        # Perfectly correlated failures within a task must travel together.
        for row, slot in zip(self.rows, self.roster):
            if int(slot[1][1:]) % 2:
                row.update(first=None, final=None)
        comparison = s.report(self.audit(), self.plan)["strata"]["common"]["comparison"]
        self.assertEqual(comparison["completionInterval"], [0, 0])
        for row in self.rows:
            row.update(first=None, final=None)
        comparison = s.report(self.audit(), self.plan)["strata"]["common"]["comparison"]
        self.assertIsNone(comparison["costRatio"])
        self.assertEqual(comparison["undefinedCostDraws"], self.plan["analysis"]["draws"])
        self.assertEqual(comparison["decision"], "inconclusive")

    def test_loss_and_uncertainty(self):
        for row, slot in zip(self.rows, self.roster):
            if slot[-1] == "candidate":
                row.update(inputTokens=90 if int(slot[1][1:]) % 2 else 40)
        a = s.report(self.audit(), self.plan)["strata"]["common"]["comparison"]
        self.assertEqual(a["decision"], "inconclusive")
        for row in self.rows:
            row["inputTokens"] = 100
        b = s.report(self.audit(), self.plan)["strata"]["common"]["comparison"]
        self.assertEqual(b["decision"], "missesTarget")

    def test_private_controls_and_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "samples"
            tasks = deepcopy(self.tasks)
            for i, (task, record) in enumerate(tasks.items()):
                path = root / task
                path.mkdir(parents=True)
                salt = bytes([i])*32
                (path / "salt").write_bytes(salt)
                for key, name, data in (("delivery", "brief.txt", task.encode()),
                                        ("oracle", "expected.json", s.canonical(fake_cases())),
                                        ("control", "example", b"synthetic")):
                    (path / key).mkdir()
                    (path / key / name).write_bytes(data)
                    record[key] = s.commit_tree(task, key, salt, s.manifest(path / key))
            bound, evidence = Path(tmp) / "bind", Path(tmp) / "logs"
            bound.write_bytes(s.canonical(self.bound))
            evidence.write_bytes(s.canonical(self.data))
            argv = ["study.py", "score", "--private", str(root), "--study-sha256", self.pin,
                    "--binding", str(bound), "--binding-sha256", self.binding_pin,
                    "--evidence", str(evidence), "--evidence-sha256", s.sha(evidence.read_bytes())]
            def invoke(status):
                out = io.StringIO()
                with patch.object(sys, "argv", argv), redirect_stdout(out):
                    self.assertEqual(s.main(), status)
                return s.decode(out.getvalue().encode())
            self.assertFalse(invoke(2)["scored"])  # Synthetic data cannot open the actual commitments.
            with patch.object(s, "verify", return_value=(self.pin, self.plan, tasks, self.roster)):
                self.assertTrue(invoke(0)["scored"])
                evidence.write_bytes(evidence.read_bytes()+b" ")
                self.assertFalse(invoke(2)["scored"])
            (path / "oracle/expected.json").write_bytes(b"{}")
            with self.assertRaises(ValueError):
                s.private(root, self.plan, tasks)
            (path / "control/link").symlink_to(bound)
            with self.assertRaises(ValueError):
                s.manifest(path)


if __name__ == "__main__":
    unittest.main()
