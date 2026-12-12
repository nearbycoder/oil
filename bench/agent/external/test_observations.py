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
    def prepare(self, names=("id-b", "id-a"), failures=None):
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
        note = self.root / "review.json"
        note_hash = save(note, review)
        self.log = dict(schema="oil.private.observations.v1", trialSha256=self.pin,
                        reviewSha256=note_hash, checksumsSha256=checksum, tasks=list(self.tasks.values()))
        for key in ("suiteId", "runId", "observationRunId", "seedSha256", "scorerSha256"):
            self.log[key] = self.plan[key]
        self.path = self.root / "observations.json"
        self.args = [sys.executable, "-IB", HERE / "private.py", "score", self.package,
                     self.archive, note, self.path, *self.flags, "--review-sha256", note_hash,
                     "--observations-sha256"]

    def score(self, status=0, log=None, pin=None):
        checksum = save(self.path, self.log if log is None else log)
        result = subprocess.run([*self.args, pin or checksum], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
        report = json.loads(result.stdout)
        self.assertEqual(report["scored"], status != 2)
        if status == 2:
            self.assertNotIn("totals", report)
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

    def test_disjoint_identity(self):
        for change in (dict(observationRunId=self.plan["runId"]),
                       dict(scorerSha256=self.plan["runnerSha256"])):
            save(self.source / "plan.json", dict(self.plan, **change))
            command("pack", self.source, self.package, status=2)


if __name__ == "__main__":
    unittest.main()
