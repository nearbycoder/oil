"""Audit synthetic archives only. Never execute a runner, compiler or reply."""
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
        self.record = dict(schema="oil.collection.v1", seconds=10, fileLimit=4 * 1024 * 1024,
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
        return result

    def test_complete_review_keeps_failures(self):
        report = self.check(0)
        self.assertEqual(report["decision"], "reviewable")
        self.assertEqual(report["attempts"], 5)
        self.assertEqual(report["outcomes"], dict(frames="timeout", batches="answer", slug="error",
                                                  parcel="refusal", stamp="missing"))
        self.assertFalse((self.plan / "first").exists())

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


if __name__ == "__main__":
    unittest.main()
