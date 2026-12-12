"""Offline integrity and mutation checks for the Apple silicon evidence."""
import contextlib
import copy
import io
import json
import tempfile
import unittest
from importlib import import_module
from pathlib import Path

run = import_module("bench.agent.apple-build.run")
PINS = {"raw.json": "08bdc49cd7012cd715b8705b799effb5ff96d70e5b23caa40f6f4ad0e223af6b",
        "repeat.json": "85e4021b66473ff12b6a3e52c4dfd6051fb458c0fec630240f2b4fc9fec43adf"}


class TestStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.plan = run.prepare(cls.root)
        cls.saved = []
        for path, expected in PINS.items():
            raw = (run.HERE / path).read_bytes()
            if run.selfhost.sha(raw) != expected:
                raise ValueError("saved measurements changed")
            cls.saved.append(json.loads(raw, object_pairs_hook=run.compare.unique_keys))

    def test_tables(self):
        self.assertEqual(self.saved[0]["drivers"], self.saved[1]["drivers"])
        for report, name in zip(self.saved, PINS, strict=True):
            table = io.StringIO()
            with contextlib.redirect_stdout(table):
                run.check(self.root, self.plan, report)
            self.assertEqual(table.getvalue(), (run.HERE / Path(name).with_suffix(".md")).read_text())

    def test_failures(self):
        for change in ("order", "round", "identity", "time", "plan"):
            data = copy.deepcopy(self.saved[0])
            row = data["rounds_ns"][2]
            sample = next(iter(row.values()))
            if change == "order":
                key = next(iter(sample))
                sample[key] = sample.pop(key)
            if change == "round":
                data["rounds_ns"].pop()
            if change == "identity":
                del data["drivers"]["pre"]
            if change == "time":
                sample["new"] = False
            if change == "plan":
                data["plan_sha256"] = "0" * 64
            with self.subTest(change=change), self.assertRaises(ValueError):
                run.check(self.root, self.plan, data)
