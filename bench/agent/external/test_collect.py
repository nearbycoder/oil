"""Exercise the local process collector and importer with offline fake runners."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(*args, status=0):
    result = subprocess.run([sys.executable, "-IB", *args], timeout=20, capture_output=True,
                            env=dict(os.environ, COLLECT_TEST_SECRET="must not leak"))
    if result.returncode != status:
        raise AssertionError((result.returncode, result.stdout, result.stderr))
    if status == 2:
        if result.stdout:
            raise AssertionError(result.stdout)
        return result.stderr
    return json.loads(result.stdout)


class Collect(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.prepared = root / "prepared"
        self.archive = root / "archive"
        self.bundle = root / "bundle"
        self.runner = root / "fake runner"
        self.trace = root / "trace"
        # This copy lacks checkout data, the private evaluator and the Oil compiler.
        only = root / "only/bench/agent"
        for name in ("external/run.py", "external/collect.py", "trials/prepare.py", "trials/trial.py"):
            (only / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(HERE.parent / name, only / name)
        self.tools = only / "external"
        plan = run(HERE.parent / "trials/prepare.py", self.prepared, "--model", "fake",
                   "--order-seed", "collect-test", "--max-output-tokens", "99", "--seconds", "1")
        self.order = plan["order"]
        self.flags = ["--trial-sha256", plan["trialSha256"], "--run-id", "fake-01"]
        self.prompts = {digest((self.prepared / "prompts" / f"{task}.txt").read_bytes()): task
                        for task in self.order}

    def fake(self, body):
        self.runner.write_text(f"""#!{sys.executable} -I
import hashlib, os, sys, time
from pathlib import Path
assert len(sys.argv) == 1 and not list(Path.cwd().iterdir())
assert 'COLLECT_TEST_SECRET' not in os.environ
assert os.environ['OIL_MODEL'] == 'fake' and os.environ['OIL_MAX_OUTPUT_TOKENS'] == '99'
assert Path(os.environ['HOME']) == Path.cwd() == Path(os.environ['TMPDIR'])
task = {self.prompts!r}[hashlib.sha256(sys.stdin.buffer.read()).hexdigest()]
with Path({str(self.trace)!r}).open('a') as trace:
    print(task, Path.cwd().name, file=trace)
Path("leftover").touch()
{body}
""")
        self.runner.chmod(0o700)

    def collect(self, status=0):
        return run(self.tools / "collect.py", self.prepared, self.archive,
                   "--runner", self.runner, *self.flags, status=status)

    def import_batch(self):
        return run(self.tools / "run.py", "import", self.prepared,
                   self.archive / "replies", self.bundle, *self.flags)

    def audit(self, result):
        review = self.archive.parent / "review.json"
        review.write_text(json.dumps(dict(
            schema="oil.external.review.v1", origin="independent", reviewer="offline-test",
            isolatedContexts=True, automaticFirstReplies=True, toolsDisabled=True,
            trialSha256=digest((self.prepared / "trial.json").read_bytes()), runId=result["runId"],
            checksumsSha256=result["checksumsSha256"], runnerSha256=digest(self.runner.read_bytes()),
            modelSnapshotSha256=digest(b"fake weights"))))
        return run(HERE / "audit.py", self.prepared, self.archive, review,
                   "--review-sha256", digest(review.read_bytes()))

    def verify(self, result):
        checks = (self.archive / "SHA256SUMS").read_bytes()
        self.assertEqual(digest(checks), result["checksumsSha256"])
        for line in checks.decode().splitlines():
            checksum, filename = line.split("  ")
            self.assertEqual(digest((self.archive / filename).read_bytes()), checksum)
        metadata = json.loads((self.archive / "collection.json").read_bytes())
        self.assertEqual(metadata["runnerSha256"], digest(self.runner.read_bytes()))
        self.assertEqual([r["task"] for r in metadata["attempts"]], self.order)
        return {r["task"]: r for r in metadata["attempts"]}

    def test_one_process_per_prompt(self):
        self.fake(r"""
os.write(1, b"  answer\r\n\xff\0")
os.write(2, b"runner stderr\r\n")
Path("usage.json").write_text('{"inputTokens":123,"outputTokens":4}')
""")
        result = self.collect()
        self.assertEqual(result["nonemptyAnswers"], 5)
        rows = self.verify(result)
        self.assertEqual(self.audit(result)["decision"], "reviewable")
        self.collect(status=2)  # Existing archives are never replaced.
        events = [s.split() for s in self.trace.read_text().splitlines()]
        self.assertEqual([name for name, cwd in events], self.order)
        self.assertEqual(len({cwd for name, cwd in events}), 5)
        imported = self.import_batch()
        for name, row in rows.items():
            self.assertEqual(imported["attempts"][name]["replySha256"], row["replySha256"])
            path = self.bundle / "first" / name
            self.assertEqual((path / "solution.oil").read_bytes(), b"  answer\r\n\xff\0")
            receipt = json.loads((path / "receipt.json").read_bytes())
            self.assertEqual((receipt["inputTokens"], receipt["outputTokens"]), (123, 4))
            self.assertEqual(receipt["elapsedMs"], row["elapsedMs"])
            self.assertEqual((self.archive / "logs" / f"{name}.stderr").read_bytes(),
                             b"runner stderr\r\n")

    def test_deadline_includes_launch(self):
        self.fake("raise AssertionError()")
        # Keep the fake clock and process operations in the detached collector.
        result = run("-c", r"""
import signal, subprocess, sys
from unittest.mock import Mock
sys.path.insert(0, sys.argv.pop(1))
import collect

now = 0
# Finish 1 ns early, 150 ms late, 1 ns late, still running after startup, exactly on time.
attempts = enumerate([599_999_999, 750_000_000, 600_000_001, None, 600_000_000])

class Child:
    pid = 42

    def __init__(self, args, *, cwd, stdout, stderr, **kwargs):
        global now
        index, self.duration = next(attempts)
        now += 400_000_000 if self.duration is not None else 1_050_000_000
        stdout.write(b"reply\x00" + bytes([index]))
        stderr.write(b"diagnostic\xff")
        usage = b'{"inputTokens":7,"outputTokens":2}' if self.duration is not None else b'{"input'
        (cwd / "usage.json").write_bytes(usage)

    def wait(self, timeout):
        global now
        if self.duration is None:
            if collect.os.killpg.called:
                assert 0 < timeout <= 5
                return -signal.SIGKILL
            assert timeout == 0
            raise subprocess.TimeoutExpired("runner", timeout)
        # A timed wait can observe a normal exit after the requested interval.
        assert timeout == 0.6
        now += self.duration
        return 0

collect.time.monotonic_ns = lambda: now
collect.subprocess.Popen = Child
collect.os.killpg = Mock()
status = collect.main()
collect.os.killpg.assert_called_once_with(Child.pid, signal.SIGKILL)
sys.exit(status)
""", self.tools, self.prepared, self.archive, "--runner", self.runner, *self.flags, status=1)
        rows = self.verify(result)
        audit = self.audit(result)
        self.assertEqual(audit["decision"], "reviewable")
        self.assertEqual(result["nonemptyAnswers"], 2)
        self.assertEqual([r["elapsedMs"] for r in rows.values()], [999, 1150, 1000, 1050, 1000])
        self.assertEqual([r["exitCode"] for r in rows.values()], [0, 0, 0, -9, 0])
        self.assertEqual((self.archive / "logs" / f"{self.order[3]}.usage").read_bytes(), b'{"input')
        imported = self.import_batch()
        for index, name in enumerate(self.order):
            status = "answer" if index in (0, 4) else "timeout"
            self.assertEqual(audit["outcomes"][name], status)
            self.assertEqual(imported["attempts"][name]["status"], status)
            path = self.bundle / "first" / name
            filename = "solution.oil" if status == "answer" else "reply.raw"
            self.assertEqual((path / filename).read_bytes(), b"reply\x00" + bytes([index]))
            self.assertEqual((self.archive / "logs" / f"{name}.stderr").read_bytes(), b"diagnostic\xff")
            if status == "timeout":
                self.assertEqual(rows[name]["reason"], "deadline")
                self.assertFalse((path / "solution.oil").exists())

    def test_partial_failures_are_counted(self):
        self.fake(r"""
if task == "frames":
    os.write(1, b"timed out\x00")
    time.sleep(30)
if task == "stamp":
    os.write(1, b"partial")
    sys.exit(9)
if task == "parcel":
    print("refuse")
    sys.exit(3)
if task == "slug":
    sys.exit(4)
print("   ")
""")
        rows = self.verify(self.collect(status=1))
        self.assertEqual(rows["stamp"]["exitCode"], 9)
        self.assertEqual(rows["frames"]["reason"], "deadline")
        imported = self.import_batch()
        self.assertEqual({k: v["status"] for k, v in imported["attempts"].items()},
                         dict(frames="timeout", stamp="error", slug="missing",
                              parcel="refusal", batches="empty"))
        raw = self.bundle / "first/frames/reply.raw"
        self.assertEqual(raw.read_bytes(), b"timed out\x00")
        report = run(HERE / "run.py", "score", self.bundle, "--import-sha256",
                     imported["importSha256"], status=1)
        totals = report["report"]["evaluation"]["totals"]
        self.assertEqual(totals, dict(attempts=5, firstCheck=0, firstBehavior=0, falsePositives=0))

    def test_limits_and_usage_errors(self):
        self.fake(r"""
if task == "frames":
    os.write(1, b"x" * 4194304)
else:
    print("answer")
    usage = {"slug":'{"outputTokens":100}', "stamp":'{"outputTokens":true}',
             "batches":'{"inputTokens":3,"inputTokens":1}'}
    if task in usage:
        Path("usage.json").write_text(usage[task])
""")
        rows = self.verify(self.collect(status=1))
        self.assertEqual(rows["frames"]["reason"], "file_limit")
        self.assertEqual(rows["slug"]["reason"], "token_budget")
        for task in ("stamp", "batches"):
            self.assertEqual(rows[task]["reason"], "invalid_usage")
        self.assertEqual(rows["parcel"]["outcome"], "answer")
        self.import_batch()

    def test_launch_errors(self):
        self.runner.write_text("#!/nonexistent-interpreter\n")
        self.runner.chmod(0o700)
        rows = self.verify(self.collect(status=1))
        for row in rows.values():
            self.assertIsNone(row["exitCode"])
            self.assertEqual(row["status"], "error")
        self.import_batch()

    def test_validate_before_first_launch(self):
        self.fake("raise AssertionError()")
        (self.prepared / "prompts" / f"{self.order[-1]}.txt").write_text("changed")
        self.assertIn(b"changed prompt", self.collect(status=2))
        self.assertFalse(self.trace.exists())
        self.assertFalse(self.archive.exists())


if __name__ == "__main__":
    unittest.main()
