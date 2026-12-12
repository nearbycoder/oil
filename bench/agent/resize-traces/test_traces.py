"""Reconstruct the saved snapshots and expected replies without executing Oil."""

import json
import tempfile
import unittest
from pathlib import Path

from . import run, traces


class Traces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(run.SAVED.read_bytes(), object_pairs_hook=run.compare.unique_keys)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, inputs = run.prepare(root)
            for key, expected in inputs.items():
                run.require(cls.data["inputs"][key], expected, key)
            cls.projects = {name: list(run.snapshots(root / run.STOCK, make()))
                            for name, make in traces.PROJECTS.items()}
        cls.frames = list(traces.frames(cls.projects["imported"][0][1][run.cases.APP]))

    def test_resizes_and_fallbacks(self):
        for target in run.compare.TARGETS:
            rows = self.data["streams"][target]
            self.assertEqual(len(rows), 38)
            self.assertEqual(sum(row["reused"] or 0 for row in rows), 75)
            self.assertEqual(sum(row["reused"] == 0 for row in rows), 15)
            for frame, row in zip(self.frames, rows, strict=True):
                self.assertEqual((row["step"], row["sha256"], row["bytes"], row["reused"]),
                                 (frame.name, run.sha(frame.data), len(frame.data), frame.skipped))
                doc = json.loads(row["response"])
                self.assertEqual(doc["ok"], not frame.error)
                self.assertEqual(doc["diagnostics"], [run.issue(frame)] if frame.error else [])
                if not frame.error:
                    self.assertEqual((doc["sourceBytes"], doc["count"], doc["reused"]), (len(frame.data), 5, 0))
                self.assertEqual(row["reference"] == "unsupported-import", frame.data.startswith(b"use "))
            by_name = {row["step"]: row for row in rows}
            first, balanced = by_name["shrink-one"], by_name["cancel-deltas"]
            self.assertEqual(first["bytes"], balanced["bytes"])
            self.assertEqual(json.loads(first["response"])["tokens"], json.loads(balanced["response"])["tokens"])
            self.assertNotEqual(first["sha256"], balanced["sha256"])
            self.assertEqual((first["reused"], balanced["reused"]), (4, 3))
            for step in ("repair", "repair-caller", "repair-name", "after-import"):
                self.assertEqual(by_name[step]["reused"], 0)

    def test_wire_comparison_rejects_stale_bytes(self):
        for frame, row in zip(self.frames, self.data["streams"]["linux-x64"], strict=True):
            reference = row["response"].encode()
            run.verify(frame, reference, reference, False)
            with self.assertRaisesRegex(ValueError, frame.name):
                run.verify(frame, reference.rstrip(), reference, False)
            if frame.skipped:
                with self.assertRaisesRegex(ValueError, frame.name):
                    run.verify(frame, reference, reference, True)
            if frame.error:
                with self.assertRaisesRegex(ValueError, frame.name):
                    run.verify(frame, reference.replace(b'"column":', b'"column":9'), reference, True)

    def test_snapshots_and_test_rows(self):
        for trace, steps in self.projects.items():
            for (step, files, lock), row in zip(steps, self.data["projects"][trace], strict=True):
                size = len(b"\n".join(files[p] for p in run.cases.SOURCES))
                self.assertEqual((step.name, run.sha(lock), size), (row["step"], row["lock"], row["sourceBytes"]))
                focused = run.risk.expected_test(step, files)["report"]
                self.assertEqual(focused["stage"], row["stage"])
                self.assertEqual(focused.get("suite", {}).get("tests"), row["tests"])
                self.assertEqual(focused.get("message"), row["message"])
                for target in run.compare.TARGETS:
                    check = row["checks"][target]
                    if step.error:
                        self.assertEqual(check["diagnostics"], [run.risk.diagnostic(step, files)])
                        self.assertIsNone(row["images"][target])
                    else:
                        self.assertEqual((check["ok"], check["sourceBytes"], check["reused"]), (True, size, 0))
                        run.compare.check_hash(row["images"][target], step.name)

    def test_import_and_membership(self):
        imported, membership = ({row["step"]: row for row in self.data["projects"][name]}
                                for name in ("imported", "membership"))
        self.assertEqual(imported["resize-pack"]["full"]["failed"], ["test_remaining"])
        self.assertEqual(imported["over-limit"]["checks"], imported["repeat-error"]["checks"])
        self.assertFalse(any(imported["repeat-error"]["cache"].values()))
        self.assertTrue(all(imported["restore"]["cache"].values()))
        self.assertEqual(imported["restore"]["images"], imported["cold"]["images"])
        self.assertEqual(membership["rename"]["full"]["missing"], ["test_remaining"])
        self.assertIsNone(membership["rename"]["cache"]["test"])
        self.assertEqual(membership["rename"]["images"], membership["cold"]["images"])
        self.assertFalse(membership["retarget"]["cache"]["runner"])
        for step in ("invalid-signature", "repeat-invalid"):
            self.assertEqual(membership[step]["tests"][-1]["diagnostic"]["code"], "E080")
            self.assertIsNone(membership[step]["cache"]["runner"])
        self.assertTrue(membership["repeat-invalid"]["cache"]["test"])
        self.assertTrue(all(membership["restore-name"]["cache"].values()))


if __name__ == "__main__":
    unittest.main()
