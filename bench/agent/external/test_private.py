"""Exercise prospective commitments with transient placeholder data only."""
import argparse
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path, obj):
    data = json.dumps(obj).encode()
    path.write_bytes(data)
    return sha(data)


def command(*args, status=0):
    result = subprocess.run([sys.executable, "-IB", HERE / "private.py", *args],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    if result.returncode != status:
        raise AssertionError((result.returncode, result.stdout, result.stderr))
    report = json.loads(result.stdout)
    if report["scored"] is not False:
        raise AssertionError(report)
    return report


class PackageFixture:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source"
        self.package = self.root / "frozen"
        self.seed = self.root / "seed"
        self.scorer = self.root / "scorer"
        for path in (self.seed, self.scorer):
            path.write_bytes(secrets.token_bytes(32))
        self.plan = dict(suiteId="test", runId="test-run", observationRunId="test-observations", model="fixture",
                         modelSnapshotSha256=sha(b"snapshot"), runnerSha256=sha(b"runner"),
                         seedSha256=sha(self.seed.read_bytes()), scorerSha256=sha(self.scorer.read_bytes()),
                         seconds=2, maxOutputTokens=10, order=["id-b", "id-a"])
        (self.source / "cases").mkdir(parents=True)
        (self.source / "prompts").mkdir()
        save(self.source / "plan.json", self.plan)
        (self.source / "guide.txt").write_bytes(b"temporary guide")
        self.marker = secrets.token_hex()
        for name in self.plan["order"]:
            (self.source / "prompts" / f"{name}.txt").write_text(secrets.token_hex())
            case = dict(id="sample", args=[], stdinHex="", stdoutHex=self.marker, stderrHex="", status=0)
            save(self.source / "cases" / f"{name}.json", dict(task=name, cases=[case]))

    def pack(self):
        result = command("pack", self.source, self.package)
        self.pin = result["trialSha256"]
        self.flags = ["--trial-sha256", self.pin, "--seed", self.seed, "--scorer", self.scorer]


class PrivatePackage(PackageFixture, unittest.TestCase):
    def test_draft_only_and_private_commitment(self):
        self.pack()
        self.assertEqual(command("verify", self.package, *self.flags)["tasks"], 2)
        draft = self.package / "draft"
        self.assertEqual(sha((draft / "trial.json").read_bytes()), self.pin)
        salt = (self.package / "oracle/salt").read_bytes()
        self.assertEqual(len(salt), 32)
        files = {str(p.relative_to(draft)): p.read_bytes() for p in draft.rglob("*") if p.is_file()}
        self.assertEqual(set(files), {"trial.json", "prompts/id-a.txt", "prompts/id-b.txt"})
        for data in files.values():
            self.assertNotIn(salt, data)
            self.assertNotIn(self.marker.encode(), data)
        for name in self.plan["order"]:
            text = (self.source / "prompts" / f"{name}.txt").read_bytes()
            other = next(n for n in self.plan["order"] if n != name)
            self.assertIn(text, files[f"prompts/{name}.txt"])
            self.assertNotIn(text, files[f"prompts/{other}.txt"])
        other = command("pack", self.source, self.root / "another")
        self.assertNotEqual(self.pin, other["trialSha256"])
        command("pack", self.source, self.package, status=2)
        # Load with the collector's exact dependency set and no tests or oracle.
        detached = self.root / "detached"
        for name in ("external/private.py", "external/run.py", "external/collect.py", "trials/prepare.py"):
            (detached / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(HERE.parent / name, detached / name)
        shutil.copytree(draft, detached / "draft")
        load = [sys.executable, "-IB", "-c",
                "import sys; sys.path.insert(0,'external'); from pathlib import Path; "
                "from private import load_draft; load_draft(Path('draft'),sys.argv[1])", self.pin]
        subprocess.run(load, cwd=detached, check=True, timeout=5)
        # The importer uses this module even when no public tasks are run.
        with (detached / "trials/prepare.py").open("ab") as f:
            f.write(b"\n# another revision\n")
        changed = subprocess.run(load, cwd=detached, capture_output=True, timeout=5)
        self.assertNotEqual(changed.returncode, 0)
        self.assertIn(b"private protocol or tool mismatch", changed.stderr)

    def test_reject_invalid_ids_files_and_cases(self):
        for order in (["id-a", "id-a"], ["../escape"], ["slug"], []):
            save(self.source / "plan.json", dict(self.plan, order=order))
            command("pack", self.source, self.package, status=2)
        save(self.source / "plan.json", dict(self.plan, model="\ud800"))
        command("pack", self.source, self.package, status=2)
        save(self.source / "plan.json", self.plan)
        path = self.source / "cases/id-a.json"
        case = json.loads(path.read_bytes())["cases"][0]
        for cases in ([], [case, case], [dict(case, status=True)], [dict(case, stdinHex="a")],
                      [dict(case, args=["\0"])], [dict(case, command="forbidden")]):
            save(path, dict(task="id-a", cases=cases))
            command("pack", self.source, self.package, status=2)
        save(path, dict(task="id-a", cases=[case]))
        (self.source / "prompts/extra").touch()
        command("pack", self.source, self.package, status=2)
        (self.source / "prompts/extra").unlink()
        (self.source / "prompts/id-a.txt").unlink()
        (self.source / "prompts/id-a.txt").symlink_to(path)
        command("pack", self.source, self.package, status=2)
        self.assertFalse(self.package.exists())

    def test_reject_inconsistent_guide_even_with_matching_file_hashes(self):
        guide = "☃\n\n## Task\n\npart of the guide".encode()
        (self.source / "guide.txt").write_bytes(guide)
        self.pack()
        command("verify", self.package, *self.flags)
        draft = self.package / "draft"
        path = draft / "trial.json"
        trial = json.loads(path.read_bytes())
        self.assertEqual(trial["guideBytes"], len(guide))

        def reject(manifest):
            command("verify", self.package, "--trial-sha256", save(path, manifest),
                    "--seed", self.seed, "--scorer", self.scorer, status=2)

        reject(dict(trial, guideSha256=sha(b"another guide")))
        reject(dict(trial, guideBytes=float(len(guide))))
        prompt = draft / "prompts/id-a.txt"
        raw = prompt.read_bytes()
        task = (self.source / "prompts/id-a.txt").read_bytes()
        trial["prompts"]["id-a"]["bytes"] = float(len(raw))
        reject(trial)
        for changed in (raw.replace(guide, b"another guide"), raw[1:], raw.replace(task, b" ")):
            prompt.write_bytes(changed)
            trial["prompts"]["id-a"] = dict(bytes=len(changed), sha256=sha(changed))
            reject(trial)

    def test_tampering(self):
        self.pack()
        for path in (self.seed, self.scorer, self.package / "draft/trial.json",
                     self.package / "draft/prompts/id-a.txt", self.package / "oracle/salt",
                     self.package / "oracle/cases/id-b.json"):
            with self.subTest(path=path):
                old = path.read_bytes()
                path.write_bytes(old + b" ")
                command("verify", self.package, *self.flags, status=2)
                path.write_bytes(old)
        (self.package / "draft/oracle").mkdir()
        command("verify", self.package, *self.flags, status=2)

    def test_data_only_audit_counts_every_missing_response(self):
        self.pack()
        trial = json.loads((self.package / "draft/trial.json").read_bytes())
        archive = self.root / "collection"
        runner = self.root / "runner"
        runner.write_bytes(b"runner")
        runner.chmod(0o700)
        inputs = argparse.Namespace(private=True, trial=self.package / "draft",
                                    trial_sha256=self.pin, runner=runner, run_id="test-run",
                                    destination=archive)
        # Replace process invocation with missing data. Never start a runner.
        summary = io.StringIO()
        with patch.object(collect, "invoke", return_value=(b"", b"", "missing", None, 4, 1)) as invoke:
            with redirect_stdout(summary):
                self.assertEqual(collect.collect(inputs), 1)
            self.assertEqual([call.args[1] for call in invoke.call_args_list],
                             [(inputs.trial / f"prompts/{t}.txt").read_bytes() for t in trial["order"]])
            runner.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "runner or run ID"):
                collect.collect(inputs)
            self.assertEqual(invoke.call_count, 2)
        checksum = json.loads(summary.getvalue())["checksumsSha256"]
        review = dict(schema="oil.external.review.v1", origin="independent", reviewer="test",
                      automaticFirstReplies=True, toolsDisabled=True, isolatedContexts=True,
                      commitmentRecordedBeforeCollection=True, casesWithheld=True, runId="test-run",
                      trialSha256=self.pin, checksumsSha256=checksum, runnerSha256=sha(b"runner"),
                      modelSnapshotSha256=sha(b"snapshot"))
        path = self.root / "review.json"
        args = ["audit", self.package, archive, path, *self.flags, "--review-sha256"]
        result = command(*args, save(path, review))
        self.assertEqual(result["outcomes"], {"id-a": "missing", "id-b": "missing"})
        for changes in (dict(casesWithheld=False), dict(commitmentRecordedBeforeCollection=False),
                        dict(modelSnapshotSha256=sha(b"other")), dict(trialSha256=sha(b"other"))):
            command(*args, save(path, dict(review, **changes)), status=2)


if __name__ == "__main__":
    unittest.main()
