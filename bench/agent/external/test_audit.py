"""Audit synthetic archives only. Never execute a runner, compiler or reply."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")
    return sha(path.read_bytes())


class Intake(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.plan = root / "prepared"
        self.archive = root / "archive"
        self.note = root / "review.json"
        prompt = subprocess.check_output([
            sys.executable, "-IB", HERE.parent / "trials/prepare.py", self.plan, "--model",
            "offline-test", "--seconds", "10", "--max-output-tokens", "10",
        ], timeout=5)
        trial = json.loads((self.plan / "trial.json").read_bytes())
        self.review = dict(schema="oil.external.review.v1", origin="independent", reviewer="test",
                           automaticFirstReplies=True, toolsDisabled=True, isolatedContexts=True,
                           trialSha256=json.loads(prompt)["trialSha256"], runId="test",
                           runnerSha256=sha(b"test runner"), modelSnapshotSha256=sha(b"test weights"))
        self.record = dict(schema="oil.collection.v1", startedUtc="2026-01-01T00:00:00+00:00",
                           seconds=10, fileLimit=4 * 1024 * 1024,
                           maxOutputTokens=10, order=trial["order"], model=trial["model"],
                           collectorSha256=sha((HERE / "collect.py").read_bytes()), attempts=[])
        for field in ("runnerSha256", "runId", "trialSha256"):
            self.record[field] = self.review[field]
        self.replies = self.archive / "replies"
        self.logs = self.archive / "logs"
        self.replies.mkdir(parents=True)
        self.logs.mkdir()
        data = {"frames": ("timeout", -9, "deadline", b"partial"),
                "batches": ("answer", 0, None, b"\xff first reply\r\n"),
                "parcel": ("refusal", 3, None, b"refused"),
                "slug": ("error", 5, "runner_exit", b"error"),
                "stamp": ("missing", 4, None, b"")}
        for i, task in enumerate(trial["order"], 1):
            status, code, reason, reply = data[task]
            meta = dict(model=trial["model"], runId="test", task=task, status=status,
                        trialSha256=self.review["trialSha256"], requestId=f"test/{i:02d}",
                        promptSha256=trial["prompts"][task]["sha256"], replySha256=sha(reply),
                        elapsedMs=10000 if status == "timeout" else 12)
            if status == "answer":
                usage = dict(inputTokens=77, outputTokens=5)
                meta.update(usage)
                save(self.logs / f"{task}.usage", usage)
            save(self.replies / f"{task}.json", meta)
            (self.replies / f"{task}.raw").write_bytes(reply)
            (self.logs / f"{task}.stderr").write_bytes(b"")
            self.record["attempts"].append(dict(meta, outcome=status, exitCode=code, reason=reason,
                                                promptBytes=trial["prompts"][task]["bytes"],
                                                replyBytes=len(reply), stderrBytes=0))
        self.seal()

    def seal(self):
        save(self.archive / "collection.json", self.record)
        sums = self.archive / "SHA256SUMS"
        sums.write_text("".join(f"{sha(p.read_bytes())}  {p.relative_to(self.archive)}\n"
                                for p in sorted(self.archive.rglob("*")) if p.is_file() and p != sums))
        self.review["checksumsSha256"] = sha(sums.read_bytes())
        self.pin = save(self.note, self.review)

    def check(self, status=2):
        p = subprocess.run([sys.executable, "-IB", HERE / "audit.py", self.plan, self.archive,
                            self.note, "--review-sha256", self.pin], capture_output=True, timeout=5)
        self.assertEqual(p.returncode, status, (p.stdout, p.stderr))
        result = json.loads(p.stdout)
        self.assertIs(result["heldOut"], False)
        if status == 2:
            self.assertNotIn("measurements", result)
        return result

    def test_complete_review_keeps_failures(self):
        report = self.check(0)
        self.assertEqual(report["decision"], "reviewable")
        self.assertEqual(report["attempts"], 5)
        self.assertEqual(report["outcomes"], dict(frames="timeout", batches="answer", slug="error",
                                                  parcel="refusal", stamp="missing"))
        self.assertEqual(report["measurements"].keys(), report["outcomes"].keys())
        self.assertEqual(report["measurements"]["batches"], dict(elapsedMs=12, inputTokens=77, outputTokens=5))
        self.assertFalse((self.plan / "first").exists())

    def test_zero_partial_and_interrupted_measurements(self):
        parcel = next(e for e in self.record["attempts"] if e["task"] == "parcel")
        parcel.update(elapsedMs=0, inputTokens=0)
        path = self.replies / "parcel.json"
        save(path, dict(json.loads(path.read_bytes()), elapsedMs=0, inputTokens=0))
        save(self.logs / "parcel.usage", dict(inputTokens=0))
        (self.logs / "frames.usage").write_bytes(b'{"inputTokens":')
        self.seal()
        rows = self.check(0)["measurements"]
        self.assertEqual(rows["parcel"], dict(elapsedMs=0, inputTokens=0, outputTokens=None))
        self.assertEqual(rows["frames"], dict(elapsedMs=10000, inputTokens=None, outputTokens=None))
        for task in ("slug", "stamp"):
            self.assertEqual(rows[task], dict(elapsedMs=12, inputTokens=None, outputTokens=None))

    def test_unverified(self):
        for field in ("isolatedContexts", "automaticFirstReplies", "toolsDisabled",
                      "modelSnapshotSha256", "reviewer", "runnerSha256", "origin"):
            with self.subTest(field=field):
                self.pin = save(self.note, {k: v for k, v in self.review.items() if k != field})
                self.assertEqual(self.check()["decision"], "rejected")
        self.pin = save(self.note, dict(self.review, origin="internal"))
        self.assertIn("excluded", self.check()["reason"])
        self.note.unlink()
        self.check()

    def test_pin_and_archive_changes(self):
        save(self.note, dict(self.review, reviewer="other"))
        self.assertIn("changed artifact", self.check()["reason"])
        self.seal()
        log = self.logs / "slug.stderr"
        log.write_text("new")
        self.assertIn("checksums", self.check()["reason"])
        log.unlink()
        log.symlink_to(self.note)
        self.assertIn("linked", self.check()["reason"])

    def test_cross_check_events_and_collector_version(self):
        self.record["attempts"][0]["elapsedMs"] += 1
        self.seal()
        self.assertIn("event mismatch", self.check()["reason"])
        self.record["collectorSha256"] = sha(b"another version")
        self.seal()
        self.assertIn("collector mismatch", self.check()["reason"])

    def test_resealed_manifest_and_event_mutations(self):
        original = self.record
        self.record = {k: v for k, v in original.items() if k != "startedUtc"}
        self.seal()
        self.check()
        for change in (dict(seconds=10.0), dict(maxOutputTokens=10.0), dict(fileLimit=4194304.0),
                       dict(startedUtc="yesterday"), dict(startedUtc="2026-01-01T00:00:00"),
                       dict(retry=True), dict(attempts=original["attempts"][:-1])):
            with self.subTest(change=change):
                self.record = dict(original, **change)
                self.seal()
                self.check()
        for task, change in (("batches", dict(elapsedMs=12.0)), ("batches", dict(outputTokens=5.0)),
                             ("batches", dict(stderrBytes=False)), ("batches", dict(attemptNumber=2)),
                             ("parcel", dict(outputTokens=1)), ("frames", dict(exitCode=-999)),
                             ("slug", dict(exitCode=0)), ("slug", dict(reason="success")),
                             ("slug", dict(reason="file_limit")), ("slug", dict(reason="token_budget")),
                             ("slug", dict(exitCode=None, reason="launch_errno_2"))):
            with self.subTest(task=task, change=change):
                self.record = deepcopy(original)
                next(e for e in self.record["attempts"] if e["task"] == task).update(change)
                self.seal()
                self.check()

    def test_stream_at_limit_cannot_be_an_answer(self):
        event = next(e for e in self.record["attempts"] if e["task"] == "batches")
        event["stderrBytes"] = self.record["fileLimit"]
        (self.logs / "batches.stderr").write_bytes(b"x" * event["stderrBytes"])
        self.seal()
        self.check()
        meta = self.replies / "batches.json"
        save(meta, dict(json.loads(meta.read_bytes()), status="error"))
        event.update(status="error", outcome="error", reason="file_limit")
        self.seal()
        self.assertEqual(self.check(0)["outcomes"]["batches"], "error")

    def test_usage_must_match_even_on_failure(self):
        path = self.logs / "batches.usage"
        original = path.read_bytes()
        for data in (b'{"inputTokens":77,"outputTokens":5,"other":0}',
                     b'{"inputTokens":77,"outputTokens":5,"outputTokens":5}', b'{"inputTokens":77}'):
            path.write_bytes(data)
            self.seal()
            self.check()
        path.write_bytes(original)
        save(self.logs / "parcel.usage", dict(inputTokens=1))
        self.seal()
        self.check()

    def test_fixture_replays_are_quarantined(self):
        task = "batches"
        event = next(e for e in self.record["attempts"] if e["task"] == task)
        for kind, source in (("reference", "tasks/private/answers/batches.oil"),
                             ("pilot", "pilot/first/batches/solution.oil"),
                             ("starter", "tasks/public/slug/solution.oil")):
            with self.subTest(kind=kind):
                raw = (HERE.parent / source).read_bytes()
                path = self.replies / "batches.json"
                save(path, dict(json.loads(path.read_bytes()), replySha256=sha(raw)))
                (self.replies / "batches.raw").write_bytes(raw)
                event.update(replySha256=sha(raw), replyBytes=len(raw))
                self.seal()
                self.assertEqual(self.check(1)["fixtureMatches"], {task: kind})

    def test_missing_measurements(self):
        (self.logs / "batches.usage").unlink()
        self.seal()
        self.assertIn("batches.usage", self.check()["reason"])
        # Even matching metadata, event and sidecar need both counts on a nonempty answer.
        event = next(e for e in self.record["attempts"] if e["task"] == "batches")
        del event["outputTokens"]
        path = self.replies / "batches.json"
        meta = json.loads(path.read_bytes())
        del meta["outputTokens"]
        save(path, meta)
        save(self.logs / "batches.usage", dict(inputTokens=77))
        self.seal()
        self.assertIn("incomplete batches.usage", self.check()["reason"])

    def test_failed_attempt_still_requires_duration(self):
        event = next(e for e in self.record["attempts"] if e["task"] == "parcel")
        path = self.replies / "parcel.json"
        meta = json.loads(path.read_bytes())
        for value in (None, False, -1, 0.0):
            event["elapsedMs"] = value
            save(path, dict(meta, elapsedMs=value))
            self.seal()
            self.check()


if __name__ == "__main__":
    unittest.main()
