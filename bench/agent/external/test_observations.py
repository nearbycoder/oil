"""Data-only observer tests. No submitted source, model or compiler runs."""
import argparse
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_private import PackageFixture, command, save, sha
import collect


class Observations(PackageFixture, unittest.TestCase):
    def prepare(self, names=("id-b", "id-a"), failures=None, sidecars=None):
        failures = failures or {}
        self.plan["order"] = list(names)
        save(self.source / "plan.json", self.plan)
        cases = [
            dict(id="binary", args=["☃"], stdinHex="ff", stdoutHex="000d0a", stderrHex="", status=0),
            dict(id="nonzero", args=[], stdinHex="", stdoutHex="", stderrHex="ff00", status=17),
        ]
        for folder in ("prompts", "cases"):
            for placeholder in (self.source / folder).iterdir():
                placeholder.unlink()
        for name in names:
            (self.source / f"prompts/{name}.txt").write_text("placeholder " + name)
            save(self.source / f"cases/{name}.json", dict(task=name, cases=cases))
        self.pack()
        runner = self.root / "runner"
        runner.write_bytes(b"runner")
        runner.chmod(0o700)
        self.archive = self.root / "collection"
        inputs = argparse.Namespace(private=True, trial=self.package / "draft", trial_sha256=self.pin,
                                    runner=runner, run_id="test-run", destination=self.archive)
        self.tasks = {}
        order = iter(names)

        def synthetic(binary, prompt, trial, cwd):
            name = next(order)
            if name in failures:
                if sidecars and name in sidecars:
                    (cwd / "usage.json").write_bytes(sidecars[name])
                return failures[name]
            save(cwd / "usage.json", dict(inputTokens=22, outputTokens=3))
            raw = ("opaque test bytes " + name).encode()
            self.tasks[name] = dict(task=name, replySha256=sha(raw), check="ok", build="ok",
                                    cases=[dict(c, outcome="exit") for c in cases])
            return raw, b"", "answer", None, 0, 7

        summary = io.StringIO()
        with patch.object(collect, "invoke", side_effect=synthetic), redirect_stdout(summary):
            collect.collect(inputs)
        checksum = json.loads(summary.getvalue())["checksumsSha256"]
        review = dict(schema="oil.external.review.v1", origin="independent", reviewer="test",
                      automaticFirstReplies=True, toolsDisabled=True, isolatedContexts=True,
                      commitmentRecordedBeforeCollection=True, casesWithheld=True, runId="test-run",
                      trialSha256=self.pin, checksumsSha256=checksum, runnerSha256=sha(b"runner"),
                      modelSnapshotSha256=sha(b"snapshot"))
        self.note = self.root / "review.json"
        self.review_hash = save(self.note, review)
        self.log = dict(schema="oil.private.observations.v1", trialSha256=self.pin,
                        reviewSha256=self.review_hash, checksumsSha256=checksum, tasks=list(self.tasks.values()))
        for key in ("suiteId", "runId", "observationRunId", "seedSha256", "scorerSha256"):
            self.log[key] = self.plan[key]
        self.path = self.root / "observations.json"
        self.args = ["score", self.package, self.archive, self.note, self.path, *self.flags]

    def score(self, status=0, log=None, pin=None, quarantine=False):
        if isinstance(log, bytes):
            self.path.write_bytes(log)
            checksum = sha(log)
        else:
            checksum = save(self.path, self.log if log is None else log)
        result = subprocess.run([sys.executable, "-IB", HERE / "private.py", *self.args,
                                 "--review-sha256", self.review_hash, "--observations-sha256",
                                 pin or checksum], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
        report = json.loads(result.stdout)
        decision = "quarantine" if quarantine else "rejected" if status == 2 else "scored"
        self.assertEqual(report["decision"], decision)
        self.assertIs(report["scored"], decision == "scored")
        if not report["scored"]:
            self.assertNotIn("totals", report)
            self.assertNotIn("taskResults", report)
        return report

    def test_deterministic_and_complete(self):
        self.prepare()
        result = self.score()
        self.assertEqual(result, self.score())
        self.log["tasks"].reverse()
        self.log["tasks"][0]["cases"].reverse()
        self.assertEqual(self.score()["taskResults"], result["taskResults"])
        self.assertEqual(result["totals"]["firstBehavior"], 2)
        self.assertEqual(result["totals"]["passedCases"], 4)
        self.assertNotIn("opaque test bytes", json.dumps(result))
        self.assertNotIn("stdoutHex", json.dumps(result))

    def test_full_denominators(self):
        names = ["ok", "check-error", "check-timeout", "build-error", "build-timeout",
                 "status", "stdout", "stderr", "timeout", "error", "no-case", "no-task"]
        failures = dict(refused=(b"decline", b"", "refusal", None, 3, 1),
                        deadline=(b"partial", b"", "timeout", "deadline", -9, 2000),
                        empty=(b" \t", b"", "answer", None, 0, 1),
                        lost=(b"", b"", "error", "runner_exit", 1, 1),
                        missing=(b"", b"", "missing", None, 4, 1))
        self.prepare([*names, *failures], failures)
        for reason in ("error", "timeout"):
            self.tasks["check-" + reason].update(check=reason, build="skipped", cases=[])
            self.tasks["build-" + reason].update(build=reason, cases=[])
            self.tasks[reason]["cases"][0].update(outcome=reason, status=None)
        self.tasks["status"]["cases"][1]["status"] = 0
        self.tasks["stdout"]["cases"][0]["stdoutHex"] = "000a"
        self.tasks["stderr"]["cases"][1]["stderrHex"] = "ff"
        self.tasks["no-case"]["cases"].pop()
        self.log["tasks"].remove(self.tasks["no-task"])
        result = self.score(1)
        self.assertEqual(result["totals"], dict(attempts=17, failedTasks=16, firstCheck=9,
                         firstBehavior=1, falsePositives=8, totalCases=34, observedCases=13,
                         passedCases=8, failedCases=26))
        rows = result["taskResults"]
        for task, code in (("status", "status"), ("stdout", "stdoutHex"), ("stderr", "stderrHex"),
                           ("error", "error"), ("timeout", "timeout"), ("no-case", "missing")):
            self.assertEqual(rows[task]["caseFailures"], {code: 1})
        for task in failures:
            self.assertFalse(rows[task]["firstCheck"])
        self.assertEqual(rows["no-task"]["failure"], "missingObservation")
        self.log["tasks"] = []
        result = self.score(1)
        self.assertEqual(result["totals"]["failedCases"], 34)
        self.assertEqual(result["totals"]["failedTasks"], 17)
        self.log["tasks"] = [dict(self.tasks["ok"], task="refused")]
        self.score(2)

    def test_reject_swaps_and_mutations(self):
        self.prepare()
        self.score(2, pin="0" * 64)
        for field in set(self.log) - {"tasks"}:
            with self.subTest(field=field):
                self.score(2, dict(self.log, **{field: "substitution"}))
        first, second = self.log["tasks"]
        for change in (dict(task=second["task"]), dict(task="unknown"),
                       dict(replySha256=second["replySha256"]), dict(check="timeout"),
                       dict(build="error"), dict(success=True)):
            self.score(2, dict(self.log, tasks=[dict(first, **change), second]))
        for change in (dict(args=[]), dict(stdinHex="00"), dict(id="unknown"), dict(id="nonzero"),
                       dict(outcome="timeout"), dict(stdoutHex="0"), dict(status=False)):
            mutation = deepcopy(self.log)
            mutation["tasks"][0]["cases"][0].update(change)
            self.score(2, mutation)
        (self.archive / "replies/id-a.raw").write_bytes(b"different")
        self.score(2)

    def test_malformed_log_is_not_an_empty_observation(self):
        self.prepare()
        raw = json.dumps(self.log).encode()
        for data in (b"", b"[]", raw[:-1], raw + b"\xff", raw + raw,
                     raw.replace(b'"id":', br'"\u0069d":"binary","id":', 1),
                     raw.replace(b'"tasks":', b'"tasks":[],"tasks":', 1)):
            self.score(2, data)
        for tasks in (None, {}, [None], [self.tasks["id-b"]] * 2):
            self.score(2, dict(self.log, tasks=tasks))
        self.path.unlink()
        command(*self.args, "--review-sha256", self.review_hash, "--observations-sha256", sha(raw),
                status=2)
        result = self.score(1, dict(self.log, tasks=[]))
        self.assertEqual(result["totals"]["failedCases"], 4)

    def test_partial_and_interrupted_cases(self):
        self.prepare()
        task = self.tasks["id-a"]
        for change in (dict(cases=None), dict(check="error", build="ok", cases=[]),
                       dict(check="ok", build="skipped", cases=[]),
                       dict(check="timeout", build="skipped"), dict(build="timeout")):
            self.score(2, dict(self.log, tasks=[dict(task, **change)]))
        case = task["cases"][0]
        for change in (dict(status=0.0), dict(status=256), dict(outcome="error", status=-9),
                       dict(outcome="timeout", status=None, stderrHex="FF"), dict(outcome="exit", status=None)):
            self.score(2, dict(self.log, tasks=[dict(task, cases=[dict(case, **change)])]))
        case.update(outcome="timeout", status=None)  # Even matching output cannot pass.
        task["cases"].pop()
        other = self.tasks["id-b"]
        other["cases"][0].update(status=1, stdoutHex="", stderrHex="aa")
        report = self.score(1)
        self.assertEqual(report["taskResults"]["id-a"]["caseFailures"], {"timeout": 1, "missing": 1})
        self.assertEqual(report["taskResults"]["id-b"]["caseFailures"],
                         {"status": 1, "stdoutHex": 1, "stderrHex": 1})
        self.assertEqual(report["totals"]["failedCases"], 3)
        self.assertEqual(report["totals"]["falsePositives"], 2)

    def test_premature_collection_timeout(self):
        self.prepare(failures={"id-a": (b"partial", b"", "timeout", "deadline", -9, 1999)})
        self.assertIn("timeout", self.score(2)["reason"])

    def test_preserve_interrupted_usage_and_collector_errors(self):
        failures = dict(deadline=(b"partial", b"", "timeout", "deadline", -9, 2000),
                        launch=(b"", b"", "error", "launch_errno_2", None, 1),
                        invalid=(b"partial", b"", "answer", None, 0, 1),
                        overrun=(b"partial", b"", "answer", None, 0, 1),
                        excess=(b"partial", b"", "error", "nonempty_missing", 4, 1))
        self.prepare(list(failures), failures, dict(deadline=b'{"inputTokens":', invalid=b'{"x":1}',
                                                   overrun=b'{"outputTokens":11}'))
        report = self.score(1)
        self.assertEqual(report["totals"]["failedTasks"], len(failures))
        self.assertEqual(report["totals"]["failedCases"], 2 * len(failures))
        self.assertEqual(report["outcomes"]["deadline"], "timeout")
        for name in failures:
            unexpected = dict(task=name, replySha256=sha(failures[name][0]),
                              check="timeout", build="skipped", cases=[])
            self.score(2, dict(self.log, tasks=[unexpected]))

    def test_independent_review_and_stale_observations(self):
        self.prepare()
        review = json.loads(self.note.read_bytes())
        for change in (dict(reviewer="\0"), dict(origin="internal"), dict(casesWithheld=1),
                       dict(commitmentRecordedBeforeCollection=False), dict(retry=True)):
            self.review_hash = save(self.note, dict(review, **change))
            self.score(2, dict(self.log, reviewSha256=self.review_hash))
        self.review_hash = save(self.note, dict(review, reviewer="another fixture"))
        self.assertIn("reviewSha256", self.score(2)["reason"])
        self.score(log=dict(self.log, reviewSha256=self.review_hash))

    def test_fixture_replay_quarantines_the_whole_batch(self):
        # Use the same local, public starter bytes as the public audit test.
        replay = (HERE.parent / "tasks/public/slug/solution.oil").read_bytes()
        self.prepare(failures={"id-a": (replay, b"", "answer", None, 0, 1)},
                     sidecars={"id-a": b'{"inputTokens":22,"outputTokens":3}'})
        result = self.score(1, quarantine=True)
        self.assertEqual(result["fixtureMatches"], {"id-a": "starter"})

    def test_disjoint_identity(self):
        for change in (dict(observationRunId=self.plan["runId"]),
                       dict(scorerSha256=self.plan["runnerSha256"])):
            save(self.source / "plan.json", dict(self.plan, **change))
            command("pack", self.source, self.package, status=2)


if __name__ == "__main__":
    unittest.main()
