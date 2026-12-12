"""Exercise the observer handoff with synthetic bytes and no execution of submissions."""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect
import observer
from test_private import PackageFixture, save, sha

BINARY = b"\xff\x00```oil\r\nopaque\r\n```\t \n"
MISSING = (b"", b"", "missing", None, 4, 1)
REFUSAL = (b"private refusal", b"", "refusal", None, 3, 1)


class Observer(PackageFixture, unittest.TestCase):
    def prepare(self, first=BINARY, second=b"another reply", **others):
        replies = {"id-b": first, "id-a": second, **others}
        self.plan["order"] = list(replies)
        save(self.source / "plan.json", self.plan)
        for name in replies:
            if name in others:
                (self.source / f"prompts/{name}.txt").write_text(f"private task {name}")
            cases = [dict(id="sample", args=[name, "", "☃\n"], stdinHex="ff000a",
                          stdoutHex=self.marker, stderrHex="dec0de", status=17),
                     dict(id="empty", args=[], stdinHex="", stdoutHex="", stderrHex="", status=0)]
            save(self.source / f"cases/{name}.json", dict(task=name, cases=cases))
        self.pack()
        runner = self.root / "runner"
        runner.write_bytes(b"runner")
        runner.chmod(0o700)
        self.archive = self.root / "collection"
        args = argparse.Namespace(private=True, trial=self.package / "draft", trial_sha256=self.pin,
                                  runner=runner, run_id=self.plan["runId"], destination=self.archive)
        attempts = iter(replies.values())

        def synthetic(binary, prompt, trial, cwd):
            reply = next(attempts)
            if isinstance(reply, bytes):
                save(cwd / "usage.json", dict(inputTokens=42, outputTokens=1))
                return reply, b"private runner diagnostic", "answer", None, 0, 1
            return reply

        summary = io.StringIO()
        with patch.object(collect, "invoke", side_effect=synthetic), redirect_stdout(summary):
            collect.collect(args)
        self.checksums = json.loads(summary.getvalue())["checksumsSha256"]
        self.note = self.root / "review.json"
        review = dict(schema="oil.external.review.v1", origin="independent", reviewer="private reviewer",
                      automaticFirstReplies=True, toolsDisabled=True, isolatedContexts=True,
                      commitmentRecordedBeforeCollection=True, casesWithheld=True, runId=self.plan["runId"],
                      trialSha256=self.pin, checksumsSha256=self.checksums,
                      runnerSha256=self.plan["runnerSha256"],
                      modelSnapshotSha256=self.plan["modelSnapshotSha256"])
        self.review_pin = save(self.note, review)

    def export(self, status=0):
        result = subprocess.run([sys.executable, "-IB", HERE / "observer.py",
                                 self.package, self.archive, self.note, *self.flags,
                                 "--review-sha256", self.review_pin], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(b"private reviewer", result.stderr)
            self.assertNotIn(str(self.root).encode(), result.stderr)
            self.assertNotIn(b"Traceback", result.stderr)
        else:
            self.assertEqual(result.stderr, b"")
        return result.stdout

    def score(self, log, status):
        path = self.root / "observations.json"
        result = subprocess.run([sys.executable, "-IB", HERE / "private.py", "score",
                                 self.package, self.archive, self.note, path, *self.flags,
                                 "--review-sha256", self.review_pin,
                                 "--observations-sha256", save(path, log)],
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
        report = json.loads(result.stdout)
        self.assertEqual(report["decision"], "rejected" if status == 2 else "scored")
        return report

    def test_exact_fields_bytes_order_and_read_only_reexport(self):
        self.prepare()

        def snapshot():
            return {p: (p.stat().st_mtime_ns, sha(p.read_bytes()) if p.is_file() else None)
                    for p in self.root.rglob("*")}

        original = snapshot()
        raw = self.export()
        self.assertEqual(raw, self.export())
        self.assertEqual(snapshot(), original)
        packet = json.loads(raw)
        tasks = packet.pop("tasks")
        self.assertEqual(packet, dict(schema="oil.private.observer.v1", suiteId="test", runId="test-run",
                                      observationRunId="test-observations", trialSha256=self.pin,
                                      checksumsSha256=self.checksums, reviewSha256=self.review_pin,
                                      seedSha256=sha(self.seed.read_bytes()),
                                      scorerSha256=sha(self.scorer.read_bytes())))
        self.assertEqual([row["task"] for row in tasks], ["id-b", "id-a"])
        for row, reply in zip(tasks, (BINARY, b"another reply")):
            name = row["task"]
            self.assertEqual(row, dict(task=name, replySha256=sha(reply), replyHex=reply.hex(), cases=[
                dict(id="sample", args=[name, "", "☃\n"], stdinHex="ff000a"),
                dict(id="empty", args=[], stdinHex="")]))
            archived = self.archive / f"replies/{name}.raw"
            self.assertEqual(bytes.fromhex(row["replyHex"]), archived.read_bytes())
        salt = (self.package / "oracle/salt").read_bytes()
        for secret in (self.marker, "private reviewer", "private runner diagnostic", "temporary guide",
                       salt.hex(), (self.source / "prompts/id-b.txt").read_text(),
                       sha((self.source / "cases/id-a.json").read_bytes())):
            self.assertNotIn(secret.encode(), raw)

    def test_handoff_and_scoring_keep_the_full_plan(self):
        self.prepare(missing=MISSING, refusal=REFUSAL, empty=b" \r\n",
                     timeout=(b"partial secret", b"", "timeout", "deadline", -9, 2000),
                     error=(b"runner secret", b"", "error", "runner_exit", 1, 10))
        raw = self.export()
        for omitted in (b"private refusal", b"partial secret", b"runner secret"):
            self.assertNotIn(omitted.hex().encode(), raw)
            self.assertNotIn(sha(omitted).encode(), raw)
        log = json.loads(raw)
        self.assertEqual([t["task"] for t in log["tasks"]], ["id-b", "id-a"])
        # Convert just the handoff and synthetic measurements to the scorer's log.
        log["schema"] = "oil.private.observations.v1"
        for task in log["tasks"]:
            self.assertEqual(sha(bytes.fromhex(task.pop("replyHex"))), task["replySha256"])
            task.update(check="ok", build="ok")
            first, second = task["cases"]
            first.update(outcome="exit", status=17, stdoutHex=self.marker, stderrHex="dec0de")
            second.update(outcome="exit", status=0, stdoutHex="", stderrHex="")
        log["tasks"][1]["cases"][0]["status"] = 0
        report = self.score(log, 1)
        self.assertEqual(report["totals"], dict(attempts=7, firstCheck=2, firstBehavior=1, failedTasks=6,
                         falsePositives=1, observedCases=4, totalCases=14, passedCases=3, failedCases=11))
        self.assertEqual(report["taskResults"]["id-a"]["caseFailures"], {"status": 1})
        self.score(dict(log, reviewSha256="0" * 64), 2)
        self.score(dict(log, tasks=[dict(log["tasks"][0], replySha256=sha(b"different"))]), 2)
        log["tasks"][0]["cases"][0]["stdinHex"] = "00"
        self.score(log, 2)

    def test_no_answers_still_has_a_bound_observation_log(self):
        self.prepare(MISSING, REFUSAL)
        log = json.loads(self.export())
        self.assertEqual(log["tasks"], [])
        log["schema"] = "oil.private.observations.v1"
        totals = self.score(log, 1)["totals"]
        self.assertEqual((totals["failedTasks"], totals["failedCases"]), (2, 4))

    def test_tamper_and_link_rejection(self):
        self.prepare()
        for path in (self.seed, self.scorer, self.package / "draft/trial.json",
                     self.package / "oracle/salt", self.package / "oracle/cases/id-a.json",
                     self.archive / "replies/id-a.raw", self.archive / "SHA256SUMS", self.note):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                self.export(2)
                path.write_bytes(original)
        path = self.archive / "replies/id-a.raw"
        path.rename(self.root / "copy")
        path.symlink_to(self.root / "copy")
        self.export(2)

    def test_rejected_review_does_not_echo_private_json(self):
        self.prepare()
        review = json.loads(self.note.read_bytes())
        self.review_pin = save(self.note, dict(review, casesWithheld=False))
        self.export(2)
        duplicate = b'{"private reviewer":1,"private reviewer":2}'
        self.note.write_bytes(duplicate)
        self.review_pin = sha(duplicate)
        self.export(2)

    def test_inconsistent_event_with_valid_pins_rejects_entire_archive(self):
        self.prepare(second=(b"partial", b"", "timeout", "deadline", -9, 1999))
        self.export(2)

    def test_replay_quarantines_otherwise_eligible_answers(self):
        replay = (HERE.parent / "tasks/public/slug/solution.oil").read_bytes()
        self.prepare(second=replay)
        self.export(1)

    def test_changed_bytes_between_audit_and_export(self):
        self.prepare()
        args = argparse.Namespace(mode="audit", package=self.package, collection=self.archive,
                                  review=self.note, review_sha256=self.review_pin, trial_sha256=self.pin,
                                  seed=self.seed, scorer=self.scorer)
        audited = observer.verify(args)
        with patch.object(observer, "verify", return_value=audited):
            for path in (self.archive / "replies/id-a.raw", self.package / "oracle/cases/id-b.json"):
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                with self.assertRaises(ValueError):
                    observer.export(args)
                path.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
