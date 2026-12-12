"""Exercise the external controller with local fixtures only."""

import hashlib
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
AGENT = HERE.parent
SEEDS = HERE.parents[2] / "bootstrap/seeds"
CPU = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
SEED = SEEDS / f"oil-linux-{CPU}"
PUBLIC = AGENT / "tasks/public"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def command(script, *args, status=0):
    result = subprocess.run([sys.executable, "-IB", script, *args], stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=30)
    if result.returncode != status:
        raise AssertionError((result.returncode, result.stdout, result.stderr))
    if status == 2:
        if result.stdout or b"external error:" not in result.stderr:
            raise AssertionError((result.stdout, result.stderr))
        return result.stderr
    return json.loads(result.stdout)


class ExternalTrial(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.trial = self.root / "prepared"
        self.jsonl = self.root / "replies.jsonl"
        self.bundle = self.root / "bundle"
        # Give the importer only the controller scripts and the prepared trial.
        only = self.root / "only/bench/agent"
        self.importer = only / "external/run.py"
        for name in ("external/run.py", "trials/trial.py", "trials/prepare.py"):
            (only / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(AGENT / name, only / name)
        self.prepare()

    def prepare(self, seed=SEED):
        run = command(AGENT / "trials/prepare.py", self.trial, "--model", "synthetic",
                      "--order-seed", "42", "--seed", seed, "--max-output-tokens", "1000")
        self.trial_hash = run["trialSha256"]
        self.rows = {}
        for task in run["order"]:
            prompt = (self.trial / "prompts" / f"{task}.txt").read_bytes()
            self.rows[task] = dict(task=task, model="synthetic", trialSha256=self.trial_hash,
                                   promptSha256=digest(prompt), runId="one", requestId=f"id-{task}")
        self.reply("batches", """fn batches(items: u64, capacity: u64) -> result<u64, bytes> {
    if capacity == 0 { err("capacity") }
    else { if items == 0 { ok(0) } else { ok(wrap_add(1, wrap_sub(items, 1) / capacity)) } }
}
""")
        self.reply("slug", (PUBLIC / "slug/solution.oil").read_text().replace("\n", "\r\n"))
        # Even a checkable payload must not give a declared refusal credit.
        self.reply("parcel", (PUBLIC / "parcel/solution.oil").read_text(), "refusal")
        self.reply("stamp", "")
        self.reply("frames", "```oil\r\n// café\r\nfn broken(\r\n```")
        self.rows["parcel"].update(inputTokens=42, outputTokens=0, elapsedMs=12)
        self.rows["stamp"].update(elapsedMs=None)

    def reply(self, task, text, status="answer"):
        self.rows[task].update(reply=text, replySha256=digest(text.encode()), status=status)

    def write_jsonl(self, rows=None):
        rows = rows if rows is not None else reversed(self.rows.values())
        self.jsonl.write_bytes(b"".join((json.dumps(r) + "\n").encode() for r in rows))

    def write_directory(self):
        directory = self.root / "replies"
        directory.mkdir()
        for task, row in self.rows.items():
            meta = row.copy()
            (directory / f"{task}.raw").write_bytes(meta.pop("reply").encode())
            (directory / f"{task}.json").write_text(json.dumps(meta))
        return directory

    def collect(self, source=None, status=0):
        return command(self.importer, "import", self.trial, source or self.jsonl, self.bundle,
                       "--trial-sha256", self.trial_hash, "--run-id", "one", status=status)

    def score(self, run, *flags, status=1):
        return command(HERE / "run.py", "score", self.bundle, "--import-sha256",
                       run["importSha256"], *flags, status=status)

    def test_both_formats_and_real_seed(self):
        self.write_jsonl()
        run = self.collect()
        self.assertFalse((self.trial / "first").exists())
        self.assertEqual(run["importSha256"], digest((self.bundle / "external.json").read_bytes()))
        self.assertEqual(list(run["attempts"]), list(self.rows))
        for task, row in self.rows.items():
            folder = self.bundle / "first" / task
            name = "reply.raw" if task in ("parcel", "stamp") else "solution.oil"
            self.assertEqual((folder / name).read_bytes(), row["reply"].encode())
            self.assertEqual(run["attempts"][task]["requestId"], row["requestId"])
        self.assertEqual(run["attempts"]["parcel"]["status"], "refusal")
        self.assertEqual(run["attempts"]["stamp"]["status"], "empty")
        self.assertIn(b"destination exists", self.collect(status=2))
        result = self.score(run)
        self.assertEqual(result["external"]["attempts"], run["attempts"])
        receipts = result["report"]["responses"]
        self.assertTrue(receipts["parcel"]["missing"])
        self.assertEqual(receipts["parcel"]["inputTokens"], 42)
        self.assertEqual(receipts["parcel"]["outputTokens"], 0)
        self.assertEqual(receipts["parcel"]["elapsedMs"], 12)
        self.assertIsNone(receipts["stamp"]["elapsedMs"])
        evaluation = result["report"]["evaluation"]
        self.assertEqual(evaluation["totals"], dict(attempts=5, firstCheck=2, firstBehavior=1,
                                                    falsePositives=1))
        self.assertTrue(evaluation["tasks"]["batches"]["firstBehavior"])
        for task, reason in (("stamp", "missing"), ("parcel", "missing"), ("frames", "check"),
                             ("slug", "run")):
            self.assertEqual(evaluation["tasks"][task]["failure"], reason)
        self.bundle = self.root / "other"
        self.assertEqual(self.collect(self.write_directory()), run)
        self.assertEqual(self.score(run), result)

    def test_build_failures_and_unanswered(self):
        # A controlled compiler stand-in accepts check and always fails build.
        seed = self.root / "fail-build"
        seed.write_text("""#!/bin/sh
case "$1" in
    check) echo '{"ok":true}' ;;
    build) exit 17 ;;
    *) exit 99 ;;
esac
""")
        seed.chmod(0o700)
        self.trial = self.root / "stub-trial"
        self.prepare(seed)
        self.reply("slug", "", "missing")
        self.reply("stamp", " \t\r\n")
        self.reply("frames", "partial output", "timeout")
        self.write_jsonl()
        run = self.collect()
        self.assertEqual(run["attempts"]["stamp"]["status"], "empty")
        self.assertEqual(run["attempts"]["frames"]["status"], "timeout")
        evaluation = self.score(run, "--seed", seed)["report"]["evaluation"]
        self.assertEqual(evaluation["totals"], dict(attempts=5, firstCheck=1, firstBehavior=0,
                                                    falsePositives=1))
        self.assertEqual(evaluation["tasks"]["batches"]["failure"], "build")
        self.assertEqual(evaluation["tasks"]["batches"]["status"], 17)

    def reference_control(self, *flags):
        # Replay only the suite's handwritten positive controls in this test.
        for task in self.rows:
            self.reply(task, (AGENT / "tasks/private/answers" / f"{task}.oil").read_text())
        self.write_jsonl()
        report = self.score(self.collect(), *flags, status=0)["report"]
        evaluation = report["evaluation"]
        self.assertEqual(evaluation["totals"], dict(attempts=5, firstCheck=5, firstBehavior=5,
                                                    falsePositives=0))
        self.assertEqual(sum(t["passedCases"] for t in evaluation["tasks"].values()), 38)
        for task, row in self.rows.items():
            self.assertEqual(evaluation["tasks"][task]["draftSha256"], row["replySha256"])

    def test_reference_control(self):
        self.reference_control()

    @unittest.skipUnless(CPU == "x64" and shutil.which("qemu-aarch64"), "requires x64 and QEMU")
    def test_arm64_reference_control(self):
        self.trial = self.root / "arm64-trial"
        arm = SEEDS / "oil-linux-arm64"
        self.prepare(arm)
        self.reference_control("--seed", arm, "--emulator", "qemu-aarch64")

    def test_no_substitutions_or_invalid_metadata(self):
        rows = list(self.rows.values())
        for change in ({"task": "../frames"}, {"task": rows[1]["task"]},
                       {"promptSha256": rows[1]["promptSha256"]}, {"trialSha256": "0" * 64},
                       {"reply": "edited"}, {"model": "alternate"}, {"runId": "two"},
                       {"requestId": rows[1]["requestId"]}, {"requestId": " "},
                       {"inputTokens": -1}, {"elapsedMs": True}, {"outputTokens": 1.5},
                       {"outputTokens": "0"}, {"status": "skip"}, {"file": "alternate.raw"}):
            with self.subTest(change=change):
                self.write_jsonl([dict(rows[0], **change), *rows[1:]])
                self.collect(status=2)
                self.assertFalse(self.bundle.exists())
        self.write_jsonl(rows[1:])
        self.assertIn(b"incomplete", self.collect(status=2))
        self.write_jsonl([*rows, rows[0]])
        self.assertIn(b"duplicate task", self.collect(status=2))
        self.write_jsonl()
        self.jsonl.write_bytes(b'{"task": "extra", ' + self.jsonl.read_bytes()[1:])
        self.assertIn(b"duplicate JSON", self.collect(status=2))
        self.rows["batches"]["status"] = "missing"
        self.write_jsonl()
        self.assertIn(b"unexpected reply", self.collect(status=2))
        self.assertFalse(self.bundle.exists())

    def test_directory_bindings(self):
        source = self.write_directory()
        extra = source / "second.raw"
        extra.touch()
        self.assertIn(b"each task", self.collect(source, status=2))
        extra.unlink()
        raw = source / "slug.raw"
        raw.write_bytes((source / "stamp.raw").read_bytes())
        self.assertIn(b"replySha256", self.collect(source, status=2))
        raw.unlink()
        raw.symlink_to(source / "stamp.raw")
        self.assertIn(b"regular file", self.collect(source, status=2))
        raw.unlink()
        raw.write_bytes(self.rows["slug"]["reply"].encode())
        (source / "stamp.json").write_bytes((source / "slug.json").read_bytes())
        self.assertIn(b"filename", self.collect(source, status=2))
        self.assertFalse(self.bundle.exists())

    def test_binary_directory_reply(self):
        source = self.write_directory()
        data = b"\xff\x00\r\n"
        (source / "frames.raw").write_bytes(data)
        meta = source / "frames.json"
        record = json.loads(meta.read_bytes())
        record.update(status="error", replySha256=digest(data))
        meta.write_text(json.dumps(record))
        run = self.collect(source)
        self.assertEqual(run["attempts"]["frames"]["bytes"], len(data))
        self.assertEqual((self.bundle / "first/frames/reply.raw").read_bytes(), data)

    def test_changed_artifacts(self):
        self.write_jsonl()
        for name in ("trial.json", "prompts/parcel.txt"):
            path = self.trial / name
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            self.assertIn(b"changed", self.collect(status=2))
            path.write_bytes(original)
        run = self.collect()
        for name in ("external.json", "trial.json", "prompts/batches.txt",
                     "first/frames/solution.oil", "first/parcel/reply.raw", "first/slug/receipt.json"):
            with self.subTest(name=name):
                path = self.bundle / name
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                self.assertIn(b"changed", self.score(run, status=2))
                path.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
