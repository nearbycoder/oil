"""Exercise multi-agent intake with temporary data and no inference or submission execution."""
import argparse
from contextlib import redirect_stdout
from copy import deepcopy
import io
from itertools import count
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect
from private import pack
from test_private import PackageFixture, save, sha


class Study(PackageFixture, unittest.TestCase):
    def setUp(self):
        # Reproducible placeholders and distinct package salts for these tests only.
        tokens = patch("secrets.token_bytes", side_effect=(i.to_bytes(32, "big") for i in count(1)))
        tokens.start()
        self.addCleanup(tokens.stop)
        super().setUp()
        self.packages = self.root / "packages"
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.runner = self.root / "runner"
        self.runner.write_bytes(b"runner")
        self.runner.chmod(0o700)
        self.flags = ["--seed", self.seed, "--scorer", self.scorer]
        self.pins = {}
        self.add("alpha", "one")
        self.add("beta", "two", order=["id-a", "id-b"])

    def add(self, agent, run, **changes):
        plan = dict(self.plan, runId=run, observationRunId="observe-" + run, model=agent,
                    modelSnapshotSha256=sha(agent.encode()))
        plan.update(changes)
        save(self.source / "plan.json", plan)
        package = self.packages / agent / run
        package.parent.mkdir(exist_ok=True, parents=True)
        self.pins[run] = pack(self.source, package)["trialSha256"]

    def command(self, *args, status=0):
        proc = subprocess.run([sys.executable, "-IB", HERE / "study.py", *args, *self.flags],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, status, (proc.stdout, proc.stderr))
        result = json.loads(proc.stdout)
        if status == 2:
            self.assertEqual(result["decision"], "rejected")
        if not result["scored"]:
            for field in ("totals", "agentTotals", "runResults", "costs", "agentCosts"):
                self.assertNotIn(field, result)
        return result

    def freeze(self):
        result = self.command("freeze", self.packages)
        self.assertEqual(result["decision"], "frozen")
        self.roster = result["study"]["runs"]
        self.pin = result["studySha256"]
        self.rows = {}
        self.index = dict(schema="oil.private.evidence.v1", reviewer="fixture",
                          studySha256=self.pin, runs=self.rows)

    def archive(self, run, failures=None, usage=None):
        plan = self.roster[run]
        draft = self.packages / plan["agentId"] / run / "draft"
        trial = json.loads((draft / "trial.json").read_bytes())
        root = self.evidence / run
        root.mkdir()
        args = argparse.Namespace(private=True, trial=draft, trial_sha256=self.pins[run],
                                  runner=self.runner, run_id=run, destination=root / "collection")
        order = iter(trial["order"])
        tasks = []

        def invoke(runner, prompt, trial, cwd):
            task = next(order)
            counts = (usage or {}).get(task, dict(inputTokens=5, outputTokens=2))
            if counts is not None:
                save(cwd / "usage.json", counts)
            if failures and task in failures:
                return failures[task]
            raw = f"fixture {run} {task}".encode()
            case = dict(id="sample", args=[], stdinHex="", stdoutHex=self.marker, stderrHex="",
                        status=0, outcome="exit")
            tasks.append(dict(task=task, replySha256=sha(raw), check="ok", build="ok", cases=[case]))
            return raw, b"", "answer", None, 0, 1

        summary = io.StringIO()
        with patch.object(collect, "invoke", side_effect=invoke), redirect_stdout(summary), \
                patch.object(collect, "datetime") as clock:
            clock.now.return_value.isoformat.return_value = "2026-01-01T00:00:00+00:00"
            collect.collect(args)
        checks = json.loads(summary.getvalue())["checksumsSha256"]
        review = dict(schema="oil.external.review.v1", origin="independent", reviewer="fixture",
                      automaticFirstReplies=True, toolsDisabled=True, isolatedContexts=True,
                      commitmentRecordedBeforeCollection=True, casesWithheld=True, runId=run,
                      trialSha256=self.pins[run], checksumsSha256=checks,
                      runnerSha256=trial["runnerSha256"], modelSnapshotSha256=trial["modelSnapshotSha256"])
        note = save(root / "review.json", review)
        log = dict(schema="oil.private.observations.v1", trialSha256=self.pins[run],
                   checksumsSha256=checks, reviewSha256=note, tasks=tasks)
        for key in ("suiteId", "runId", "observationRunId", "seedSha256", "scorerSha256"):
            log[key] = trial[key]
        self.rows[run] = dict(status="collected", trialSha256=self.pins[run], reviewSha256=note,
                              observationsSha256=save(root / "observations.json", log))
        return log

    def score(self, status=0, index=None, pin=None):
        path = self.evidence / "index.json"
        if isinstance(index, bytes):
            path.write_bytes(index)
            checksum = sha(index)
        else:
            checksum = save(path, self.index if index is None else index)
        return self.command("score", self.packages, self.evidence, "--study-sha256", self.pin,
                            "--index-sha256", pin or checksum, status=status)

    def test_replay_and_repetitions(self):
        self.add("alpha", "three")
        self.freeze()
        for run in reversed(self.roster):
            self.archive(run)
        result = self.score()
        self.assertEqual(result, self.score())
        self.assertEqual(result["totals"]["passedRuns"], 3)
        self.assertEqual(result["totals"]["firstBehavior"], 6)
        self.assertEqual(result["agentTotals"]["alpha"]["plannedRuns"], 2)
        self.assertEqual(result["agentTotals"]["beta"]["attempts"], 2)
        self.assertNotIn(self.marker, json.dumps(result))
        self.assertNotIn("fixture one", json.dumps(result))

    def test_costs_include_failures_and_pool_repetitions_by_behavior(self):
        self.add("alpha", "three")
        self.freeze()
        self.archive("one")
        self.archive("three", {"id-b": (b"declined", b"", "refusal", None, 3, 4)},
                     usage={"id-b": dict(inputTokens=7, outputTokens=0)})
        log = self.archive("two", {"id-b": (b"partial", b"", "timeout", "deadline", -9, 2000)},
                           usage={"id-b": dict(inputTokens=9, outputTokens=3)})
        log["tasks"][0]["cases"][0]["status"] = 1  # Checked, but failed behavior.
        self.rows["two"]["observationsSha256"] = save(self.evidence / "two/observations.json", log)
        result = self.score(1)
        self.assertEqual(result, self.score(1))
        self.assertEqual(result["totals"]["firstCheck"], 4)
        self.assertEqual(result["totals"]["firstBehavior"], 3)
        self.assertEqual(result["runResults"]["three"]["measurements"]["id-b"],
                         dict(elapsedMs=4, inputTokens=7, outputTokens=0))
        for scope, measured, successes, values in (
                (result["runResults"]["three"]["costs"], 2, 1, (5, 12, 2)),
                (result["agentCosts"]["alpha"], 4, 3, (7, 22, 6)),
                (result["costs"], 6, 3, (2008, 36, 11))):
            for key, total in zip(("elapsedMs", "inputTokens", "outputTokens"), values):
                self.assertEqual(scope[key], dict(measuredAttempts=measured, missingAttempts=0,
                                 observedTotal=total, status="complete",
                                 perSuccess=dict(numerator=total, denominator=successes)))
        beta = result["agentCosts"]["beta"]
        self.assertEqual(beta, result["runResults"]["two"]["costs"])
        for key, value in dict(elapsedMs=2001, inputTokens=14, outputTokens=5).items():
            self.assertEqual(beta[key], dict(measuredAttempts=2, missingAttempts=0,
                             observedTotal=value, status="noSuccesses", perSuccess=None))

    def test_cost_coverage_distinguishes_zero_partial_and_absent_usage(self):
        self.freeze()
        self.archive("one", {"id-b": (b"declined", b"", "refusal", None, 3, 0)},
                     usage={"id-a": dict(inputTokens=0, outputTokens=0), "id-b": dict(outputTokens=0)})
        self.archive("two", {"id-a": (b"", b"", "missing", None, 4, 1),
                             "id-b": (b" ", b"", "answer", None, 0, 2)},
                     usage={"id-a": None, "id-b": None})
        result = self.score(1)
        alpha = result["agentCosts"]["alpha"]
        self.assertEqual(alpha["inputTokens"], dict(measuredAttempts=1, missingAttempts=1,
                         observedTotal=0, status="incomplete", perSuccess=None))
        self.assertEqual(alpha["outputTokens"], dict(measuredAttempts=2, missingAttempts=0,
                         observedTotal=0, status="complete", perSuccess=dict(numerator=0, denominator=1)))
        self.assertEqual(result["costs"]["elapsedMs"]["perSuccess"], dict(numerator=4, denominator=1))
        for key, measured in (("inputTokens", 1), ("outputTokens", 2)):
            self.assertEqual(result["agentCosts"]["beta"][key], dict(measuredAttempts=0, missingAttempts=2,
                             observedTotal=None, status="incomplete", perSuccess=None))
            self.assertEqual(result["costs"][key], dict(measuredAttempts=measured, missingAttempts=4 - measured,
                             observedTotal=0, status="incomplete", perSuccess=None))

    def test_failed_skipped_refused_and_partial_runs_keep_all_denominators(self):
        for run in ("three", "four", "five"):
            self.add("beta", run)
        self.freeze()
        self.archive("one")
        for run, status in zip(("two", "three", "four", "five"), ("failed", "skipped", "refused", "partial")):
            self.rows[run] = dict(trialSha256=self.pins[run], status=status, reason="interrupted")
        result = self.score(1)
        self.assertEqual(result["totals"], dict(plannedRuns=5, passedRuns=1, failedRuns=4,
                         attempts=10, firstBehavior=2, firstCheck=2, falsePositives=0,
                         failedTasks=8, totalCases=10, observedCases=2, passedCases=2, failedCases=8))
        self.assertEqual(result["agentTotals"]["beta"]["failedTasks"], 8)
        for key, total in dict(elapsedMs=2, inputTokens=10, outputTokens=4).items():
            self.assertEqual(result["costs"][key], dict(measuredAttempts=2, missingAttempts=8,
                             observedTotal=total, status="incomplete", perSuccess=None))
            self.assertEqual(result["agentCosts"]["beta"][key], dict(measuredAttempts=0, missingAttempts=8,
                             observedTotal=None, status="incomplete", perSuccess=None))
        for run, row in self.rows.items():
            if run != "one":
                entry = result["runResults"][run]
                self.assertFalse(entry["passed"])
                self.assertEqual(entry["reason"], "interrupted")
                for task in ("id-a", "id-b"):
                    self.assertEqual(entry["taskResults"][task]["failure"], "run." + row["status"])
                    self.assertEqual(entry["measurements"][task],
                                     dict(elapsedMs=None, inputTokens=None, outputTokens=None))

    def test_incomplete_observations_and_nonanswers_cannot_pass(self):
        self.freeze()
        log = self.archive("one")
        self.archive("two", {"id-a": (b"partial", b"", "timeout", "deadline", -9, 2000),
                             "id-b": (b"declined", b"", "refusal", None, 3, 2)})
        log["tasks"].pop()
        log["tasks"][0]["cases"] = []
        self.rows["one"]["observationsSha256"] = save(self.evidence / "one/observations.json", log)
        result = self.score(1)
        self.assertEqual(result["totals"]["passedRuns"], 0)
        self.assertEqual(result["totals"]["attempts"], 4)
        self.assertEqual(result["totals"]["failedCases"], 4)
        self.assertEqual(result["totals"]["falsePositives"], 1)
        tasks = result["runResults"]["one"]["taskResults"]
        self.assertEqual(tasks["id-a"]["failure"], "missingObservation")
        self.assertEqual(tasks["id-b"]["caseFailures"], {"missing": 1})
        self.assertEqual(result["runResults"]["two"]["outcomes"], {"id-a": "timeout", "id-b": "refusal"})

    def test_complementary_partial_logs_do_not_make_a_passing_run(self):
        self.freeze()
        for run in self.roster:
            log = self.archive(run)
            log["tasks"].pop()  # Opposite orders leave a different success in each log.
            self.rows[run]["observationsSha256"] = save(self.evidence / run / "observations.json", log)
        result = self.score(1)
        self.assertEqual(result["totals"]["firstBehavior"], 2)
        self.assertEqual(result["totals"]["attempts"], 4)
        self.assertEqual(result["totals"]["passedRuns"], 0)
        self.assertTrue(all(not row["passed"] for row in result["runResults"].values()))
        self.assertEqual(result["costs"]["inputTokens"]["perSuccess"], dict(numerator=20, denominator=2))

    def test_incomplete_or_linked_inputs(self):
        self.freeze()
        self.archive("one")
        self.archive("two")
        for path in (self.evidence / "one/observations.json", self.evidence / "two/collection",
                     self.packages / "alpha/one/draft", self.packages / "beta/two"):
            with self.subTest(path=path):
                moved = self.root / "moved"
                path.rename(moved)
                self.score(2)
                path.symlink_to(moved)
                self.score(2)
                path.unlink()
                moved.rename(path)

    def test_omitted_duplicate_or_substituted_evidence(self):
        self.freeze()
        self.archive("one")
        self.score(2)
        self.rows["two"] = dict(trialSha256=self.pins["two"], status="skipped", reason="cancelled")
        self.score(1)
        self.score(2, pin="0" * 64)
        for change in (dict(studySha256="0" * 64), dict(reviewer=" "), dict(totals={}),
                       dict(runs=dict(self.rows, extra=self.rows["two"]))):
            self.score(2, dict(self.index, **change))
        for change in (dict(reason=""), dict(status="passed"), dict(firstBehavior=2),
                       dict(measurements={"id-a": dict(elapsedMs=0, inputTokens=0, outputTokens=0)}),
                       dict(trialSha256=self.pins["one"]), dict(status="collected")):
            index = deepcopy(self.index)
            index["runs"]["two"].update(change)
            self.score(2, index)
        raw = json.dumps(self.index).encode()
        self.score(2, raw.replace(b'"two":', b'"two":{},"two":', 1))
        self.archive("two")
        self.score(2, dict(self.index, runs={"one": self.rows["one"],
                   "two": dict(trialSha256=self.pins["two"], status="partial", reason="lost")}))
        for name, field in (("review.json", "reviewSha256"), ("observations.json", "observationsSha256")):
            target = self.evidence / "two" / name
            original = target.read_bytes()
            target.write_bytes((self.evidence / "one" / name).read_bytes())
            self.rows["two"][field] = sha(target.read_bytes())
            self.score(2)
            target.write_bytes(original)
            self.rows["two"][field] = sha(original)
        (self.evidence / "one/collection/replies/id-b.raw").write_bytes(b"changed")
        self.score(2)

    def test_changed_roster_even_for_unavailable_runs(self):
        self.add("alpha", "extra")
        self.freeze()
        for run in self.pins:
            self.rows[run] = dict(trialSha256=self.pins[run], status="skipped", reason="offline")
        result = self.score(1)
        self.assertEqual(result["totals"]["failedRuns"], 3)
        self.assertEqual(result["totals"]["attempts"], 6)
        package = self.packages / "alpha/extra"
        moved = self.packages / "beta/extra"
        package.rename(moved)
        self.score(2)
        shutil.rmtree(moved)
        self.assertIn("precollection", self.score(2)["reason"])

    def test_mismatched_packages_and_reused_ids(self):
        for change in (dict(seconds=3), dict(maxOutputTokens=12), dict(suiteId="other"),
                       dict(model="different"), dict(modelSnapshotSha256=sha(b"changed")),
                       dict(runnerSha256=sha(b"changed")), dict(observationRunId="one"),
                       dict(observationRunId="observe-two")):
            with self.subTest(change=change):
                self.add("alpha", "third", **change)
                self.command("freeze", self.packages, status=2)
                shutil.rmtree(self.packages / "alpha/third")
        self.add("alpha", "two")
        self.command("freeze", self.packages, status=2)
        shutil.rmtree(self.packages / "alpha/two")
        for path in ("prompts/id-a.txt", "cases/id-a.json", "guide.txt"):
            source = self.source / path
            original = source.read_bytes()
            source.write_bytes(original + b" ")
            self.add("alpha", "third")
            self.command("freeze", self.packages, status=2)
            shutil.rmtree(self.packages / "alpha/third")
            source.write_bytes(original)
        shutil.rmtree(self.packages / "beta")
        self.command("freeze", self.packages, status=2)

    def test_quarantine_suppresses_all_scores(self):
        self.freeze()
        self.archive("one")
        raw = (HERE.parent / "tasks/public/slug/solution.oil").read_bytes()
        self.archive("two", {"id-b": (raw, b"", "answer", None, 0, 1)})
        result = self.score(1)
        self.assertEqual(result["decision"], "quarantine")
        self.assertEqual(result["fixtureMatches"], {"two": {"id-b": "starter"}})


if __name__ == "__main__":
    unittest.main()
