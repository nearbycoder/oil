"""Local builds, optional ARM64 replay and synthetic tests for the Mac collector."""

import copy
from importlib import import_module
import json
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

run = import_module("bench.agent.apple-tools.run")
measure = run.measure


class Suite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / "suite"
        before = signal.signal(signal.SIGALRM, measure.timeout)
        cls.addClassCleanup(signal.signal, signal.SIGALRM, before)
        cls.plan = run.prepare(cls.root, self_test=True)

    def test_bundle(self):
        self.assertEqual(len(self.plan["tools"]), 8)
        self.assertEqual(len(self.plan["cases"]), 17)
        self.assertEqual(json.loads((self.root / "plan.json").read_bytes()), self.plan)
        self.assertEqual({c["oil"][0] for c in self.plan["cases"].values()}, run.SOURCES.keys())
        # Execute from elsewhere in isolated mode. A Linux run must never time.
        proc = subprocess.run([sys.executable, "-IB", self.root / "measure.py"],
                              cwd=self.root.parent, capture_output=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(b"requires native Apple silicon", proc.stderr)
        changed = copy.deepcopy(self.plan)
        changed["files"]["data/csv"]["bytes"] += 1
        with self.assertRaisesRegex(ValueError, "bundle file changed"):
            measure.verify_files(self.root, changed)

    def test_native_slice(self):
        for cpu in (0x01000007, 0x0100000C):
            thin = struct.pack("<II", 0xFEEDFACF, cpu)
            universal = struct.pack(">IIIIIII", 0xCAFEBABE, 1, cpu, 0, 0, 0, 0)
            for data in (thin, universal):
                self.assertEqual(measure.has_arm64(data), cpu == 0x0100000C)

    def test_bad_output_exit_or_stderr(self):
        spec = dict(self.plan["cases"]["sum"], stdout=measure.identity(b"ok"))
        for code in ("print('bad')", "print('ok',end=''); exit(1)",
                     "import sys; print('ok',end=''); print('bad',file=sys.stderr)"):
            spec["native"] = [sys.executable, "-IBc", code]
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, "exited"):
                measure.invoke(self.root, self.root.parent, spec, "native")

    def test_schedule(self):
        names = self.plan["cases"]
        for count in (6, 31):
            order = list(measure.schedule(names, count, 42))
            self.assertEqual(order, list(measure.schedule(reversed(names), count, 42)))
            self.assertNotEqual(order, list(measure.schedule(names, count, 43)))
            self.assertEqual(len(order), count + measure.WARMUPS)
            for name in names:
                first = [dict(row)[name] for row in order]
                self.assertEqual(set(first[:2]), {"oil", "native"})
                self.assertLessEqual(abs(2 * first[2:].count("oil") - count), 1)
        for count in (True, 5, 1002):
            with self.assertRaises(ValueError):
                list(measure.schedule(names, count, 1))

    def test_paired_sign_interval(self):
        # Compare the standalone implementation with the repository analysis.
        for count in (6, 7, 30, 31, 61, 101):
            oil = [1000 + i % 11 for i in range(count)]
            native = [1000 + i % 9 for i in range(count)]
            raw = [[["case", "oil", 100, 1]]] * 2
            raw += [[["case", "native", a, b]] for a, b in zip(oil, native)]
            row = measure.summarize(["case"], raw)["case"]
            expected = run.compare.compare(native, oil, 5)
            for key in ("interval_95_pct", "paired_median_pct", "wins", "ties", "losses"):
                self.assertEqual(row[key], expected[key])
            self.assertEqual(row["oil_ms"], expected["after_ms"])
            self.assertEqual(row["native_ms"], expected["before_ms"])

    def synthetic(self, missing=False):
        peers = {c["native"][0]: measure.identity(b"fixture") for c in self.plan["cases"].values()}
        if missing:
            peers["/usr/bin/jq"] = None

        def invoke(root, work, spec, side):
            if side == "native":
                return 100
            return {"ohead": 120, "otail": 80}.get(spec["oil"][0], 100)

        with patch.object(measure.platform, "system", return_value="Darwin"), \
                patch.object(measure.platform, "machine", return_value="arm64"), \
                patch.object(measure.platform, "mac_ver", return_value=("fixture",)), \
                patch.object(subprocess, "check_output", return_value="fixture"), \
                patch.object(measure, "native_tools"), \
                patch.object(measure, "system_tools", return_value=peers), \
                patch.object(measure, "invoke", side_effect=invoke) as calls:
            report = measure.collect(self.root, 6, 123)
        jobs = measure.jobs_for(self.plan, peers)
        self.assertEqual(calls.call_count, len(self.plan["cases"]) + len(jobs) * (1 + 2 * 8))
        return json.loads(json.dumps(report))

    def test_results(self):
        for missing in (True, False):
            report = self.synthetic(missing)
            results = run.analyze(self.plan, report)
            self.assertEqual(results["first_lines"]["status"], "slower")
            self.assertEqual(results["last_bytes"]["status"], "faster")
            self.assertEqual(results["upper"]["status"], "inconclusive")
            self.assertEqual(results["names"]["status"], "unavailable" if missing else "inconclusive")

    def test_offline_rebuild(self):
        raw = self.root.parent / "synthetic.json"
        raw.write_text(json.dumps(self.synthetic(missing=True)))
        output = subprocess.check_output([sys.executable, "-IB", run.HERE / "run.py", "--check", raw],
                                         cwd=self.root.parent, text=True)
        for status in ("slower", "faster", "inconclusive", "unavailable"):
            self.assertIn(f"| {status} |", output)

    def test_invalid_reports(self):
        report = self.synthetic()
        for change in ("runs", "order", "side", "time", "tool", "command", "status", "median", "peer"):
            bad = copy.deepcopy(report)
            row = bad["rounds"][0]
            if change == "runs":
                bad["rounds"].pop()
            if change == "order":
                row.reverse()
            if change == "side":
                row[0][1] = "native" if row[0][1] == "oil" else "oil"
            if change == "time":
                row[0][2] = True
            if change == "tool":
                bad["plan"]["tools"]["ojq"]["image"]["bytes"] += 1
            if change == "command":
                bad["plan"]["cases"]["upper"]["native"].pop()
            if change == "status":
                bad["summary"]["first_lines"]["status"] = "faster"
            if change == "median":
                bad["summary"]["sum"]["oil_ms"] = 0
            if change == "peer":
                del bad["peers"]["/usr/bin/awk"]
            with self.subTest(change=change), self.assertRaises(ValueError):
                run.analyze(self.plan, bad)
