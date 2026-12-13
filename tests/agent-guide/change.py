#!/usr/bin/env python3
"""Run the locked edit in AGENTS.md from the checkout root."""

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


class ChangeGuide(unittest.TestCase):
    def test_route(self):
        guide = Path("AGENTS.md").read_text(encoding="utf-8")
        script, = re.findall(r"^```shell\n(.*?)^```$", guide, re.M | re.S)
        with tempfile.TemporaryDirectory(prefix="oil guide ") as tmp:
            run = subprocess.run(
                ["bash", "-eu", "-c", script], env=dict(os.environ, TMPDIR=tmp),
                capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            start, = Path(tmp).glob("*/start.json")
            before = json.loads(start.read_bytes())["snapshot"]
            plan = json.loads(start.with_name("plan.json").read_bytes())
            diff = json.loads(start.with_name("diff.json").read_bytes())

        lines = run.stdout.splitlines()
        refs = json.loads(lines[0])
        self.assertEqual((refs["view"], refs["snapshot"], refs["next"]), ("refs", before, None))
        self.assertTrue(any(row[7:9] == ["call", "Route"] for row in refs["rows"]))
        self.assertEqual(plan["before"], before)
        self.assertNotEqual(plan["after"], before)
        self.assertEqual((diff["planSha256"], diff["next"]), (plan["planSha256"], None))
        self.assertIn("speed_limit: option<u64>", diff["text"])
        self.assertIn("+++ b/Oil.lock", diff["text"])
        self.assertIn(diff["text"], run.stdout)

        validate, apply, build, speed, capped, rollback = map(json.loads, lines[-6:])
        for command, receipt in (("validate", validate), ("apply", apply), ("rollback", rollback)):
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["command"], command)
            self.assertEqual(receipt["planSha256"], plan["planSha256"])
            self.assertEqual(receipt["tests"], 4)
            expected = (before, plan["after"]) if command != "rollback" else (plan["after"], before)
            self.assertEqual((receipt["before"], receipt["after"]), expected)
        self.assertTrue(build["ok"] and build["locked"])
        self.assertEqual(build["artifact"]["sha256"], apply["images"]["after"])
        self.assertEqual((speed, capped), (12, 12))


if __name__ == "__main__":
    unittest.main()
