"""Exercise offline prompt creation and first-answer storage without private files."""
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
ROOT = HERE.parents[2]
SUITE = HERE.parent / "tasks"
CPU = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
SEED = ROOT / "bootstrap/seeds" / f"oil-linux-{CPU}"


def command(script, *args, data=b"", status=0):
    result = subprocess.run([sys.executable, "-IB", script, *args], input=data,
                            capture_output=True, timeout=20)
    if result.returncode != status:
        raise AssertionError((result.returncode, result.stdout, result.stderr))
    return result


class OfflineTrial(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        # The collector gets neither the evaluator nor any private fixture.
        self.runner = root / "only/bench/agent/trials"
        self.runner.mkdir(parents=True)
        for script in ("prepare.py", "trial.py"):
            shutil.copy(HERE / script, self.runner)
        tasks = self.runner.parent / "tasks"
        shutil.copytree(SUITE / "public", tasks / "public")
        shutil.copy(SUITE / "SHA256SUMS", tasks)
        self.guide = root / "guide.txt"
        self.guide.write_text("Guide for this run.\n")
        self.trial = root / "trial"
        self.prepare(self.trial)

    def prepare(self, path):
        return command(self.runner / "prepare.py", path, "--guide", self.guide,
                       "--seed", SEED, "--model", "test", "--order-seed", "42")

    def capture(self, *args, **kwargs):
        return command(self.runner / "trial.py", "capture", self.trial, *args, **kwargs)

    def score(self):
        return command(HERE / "trial.py", "score", self.trial, status=1)

    def test_detached_prompts(self):
        other = self.trial.with_name("repeat")
        run = json.loads(self.prepare(other).stdout)
        record = (self.trial / "trial.json").read_bytes()
        self.assertEqual(record, (other / "trial.json").read_bytes())
        self.assertEqual(run["trialSha256"], hashlib.sha256(record).hexdigest())
        for task in run["order"]:
            path = self.trial / "prompts" / (task + ".txt")
            text = path.read_bytes()
            self.assertEqual(text, (other / "prompts" / path.name).read_bytes())
            self.assertIn(self.guide.read_bytes(), text)
            for source in (SUITE / "public" / task).iterdir():
                self.assertIn(source.read_bytes(), text)
            for name in set(run["order"]) - {task}:
                self.assertNotIn((SUITE / "public" / name / "TASK.md").read_bytes(), text)

    def test_capture_and_score(self):
        answer = b"bad code\r\n"
        self.capture("frames", "--elapsed-ms", "12", data=answer)
        self.capture("frames", data=b"second", status=1)
        original = self.trial / "first/frames/solution.oil"
        self.assertEqual(original.read_bytes(), answer)
        self.assertIn(b"before scoring", self.score().stderr)
        self.capture("batches", "--missing")
        for name in ("slug", "parcel", "stamp"):
            self.capture(name, data=(SUITE / "public" / name / "solution.oil").read_bytes())
        report = json.loads(self.score().stdout)
        self.assertEqual(report["responses"]["frames"]["elapsedMs"], 12)
        result = report["evaluation"]
        self.assertEqual(result["tasks"]["batches"]["failure"], "missing")
        self.assertEqual(result["totals"], dict(attempts=5, firstCheck=3, firstBehavior=0,
                                                falsePositives=3))
        original.write_bytes(b"edited")
        self.assertIn(b"changed artifact", self.score().stderr)

    def test_modified_prompt_rejected(self):
        (self.trial / "prompts/frames.txt").write_bytes(b"unexpected")
        self.assertIn(b"changed artifact", self.capture("frames", data=b"answer", status=1).stderr)


if __name__ == "__main__":
    unittest.main()
