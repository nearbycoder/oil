"""Replay every clean case, then try stale inputs and altered evidence."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from . import fixtures, oracle


class CleanEdits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.work = Path(scratch.name).resolve()
        cls.output = cls.work / "clean run"
        cls.results = oracle.collect(cls.output)["projects"]
        cls.tools = cls.work / "tools"
        oracle.prepare(cls.tools)

    def test_release_recording(self):
        oracle.verify(oracle.HERE / "v0.2.0.json", self.output)
        self.assertEqual(set(self.results), {"small", "large"})
        for name, cases in self.results.items():
            self.assertEqual(list(cases), list(fixtures.EDITS))
            self.assertEqual(sum(c["buildExit"] == 0 for c in cases.values()), 14)
            self.assertEqual(sum(c["testExit"] == 0 for c in cases.values()), 13)
            base = cases["base"]
            self.assertEqual(base["check"]["count"], 19 if name == "small" else 4121)
            self.assertEqual(base["run"]["stdout"], "27\n" if name == "small" else "2102281\n")
            self.assertEqual(cases["bad-test"]["run"], base["run"])
            self.assertEqual([t["ok"] for t in cases["bad-test"]["tests"]], [False, True])
            for edit in oracle.REJECTIONS:
                self.assertTrue(cases[edit]["baseline"]["ok"])
                self.assertTrue(all("ok" not in row for row in cases[edit]["tests"]))
                for key in ("run", "image", "map", "snapshot"):
                    self.assertNotIn(key, cases[edit])

    def test_edits_reconstruct_locked_projects(self):
        # Exercise the public generator independently of the collection path.
        for name in fixtures.PROJECTS:
            for edit in fixtures.EDITS:
                with self.subTest(name=name, edit=edit):
                    case = self.results[name][edit]
                    source = self.output / name / edit / "project"
                    files, graph = fixtures.project(name, edit)
                    self.assertEqual({p.name: p.read_bytes() for p in source.iterdir()}, files)
                    self.assertEqual(json.loads((source.parent / "graph.json").read_bytes()), graph)
                    if edit == "base":
                        continue
                    parent = fixtures.project(name, case["parent"])[0]
                    for path in case["changed"]:
                        if path in files:
                            parent[path] = files[path]
                        else:
                            del parent[path]
                    self.assertEqual(parent, files)
            self.assertEqual(fixtures.project(name, "rollback"), fixtures.project(name, "base"))

    def test_refuse_existing_paths(self):
        base = self.output / "small/base/project"
        with self.assertRaises(FileExistsError):
            fixtures.materialize("small", "failed", base)
        with self.assertRaises(FileExistsError):
            oracle.collect(self.output)
        self.assertEqual((base / "Oil.lock").read_bytes(), fixtures.project("small", "base")[0]["Oil.lock"])

    def test_reject_stale_lock(self):
        project = self.work / "stale"
        fixtures.materialize("small", "constant", project)
        (project / "Oil.lock").write_bytes(fixtures.project("small", "base")[0]["Oil.lock"])
        args = [self.tools / oracle.DRIVER, "build", *oracle.FLAGS, "-o", "image"]
        report = json.loads(oracle.execute(args, project, status=2))
        self.assertEqual(report, oracle.project_report(
            "build", "pack", 2, message="opack: Oil.lock mismatch: rates.oil"))
        self.assertFalse((project / "image").exists())

    def test_reject_stale_map_for_identical_image(self):
        small = self.output / "small"
        self.assertEqual((small / "base/image").read_bytes(), (small / "location/image").read_bytes())
        graph = json.loads((small / "location/graph.json").read_bytes())
        sources = [arg for m in graph["modules"] for arg in ("--source", m["path"])]
        args = [self.tools / "oaddr", "--image", small / "location/image", "--snapshot",
                *sources, small / "base/image.map"]
        proc = subprocess.run(args, cwd=small / "location/project", capture_output=True, timeout=5)
        self.assertEqual((proc.returncode, proc.stdout, proc.stderr),
                         (2, b"", b"oaddr: source does not match map\n"))

    def test_detect_altered_evidence(self):
        copy = shutil.copytree(self.output, self.work / "copy")
        oracle.verify(copy, self.output)
        for path in ("small/body/stdout", "small/dependency/image", "small/rename/image.map",
                     "large/bad-effect/check.json", "large/base/test.json", "report.json"):
            with self.subTest(path=path):
                (copy / path).write_bytes(b"stale")
                with self.assertRaisesRegex(ValueError, path):
                    oracle.verify(copy, self.output)
                shutil.copyfile(self.output / path, copy / path)
        (copy / "small/failed/image").touch()
        with self.assertRaisesRegex(ValueError, "small/failed/image"):
            oracle.verify(copy, self.output)
