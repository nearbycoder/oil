"""Check timing balance and the saved project build comparison offline."""

import itertools
import json
import unittest
from collections import Counter
from pathlib import Path

from . import run


class ProjectEdits(unittest.TestCase):
    def test_balance(self):
        rows = list(run.schedule())[run.WARMUPS:]
        self.assertEqual(len(rows), run.ROUNDS)
        for job in run.JOBS:
            orders, leaders = Counter(), Counter()
            for row in rows:
                pairs = [(p, v) for j, p, v in row if j == job]
                orders[tuple(p for p, _ in pairs)] += 1
                for position, (phase, versions) in enumerate(pairs):
                    self.assertCountEqual(versions, run.DRIVERS)
                    leaders[phase, position, versions[0]] += 1
            self.assertEqual(orders, Counter(itertools.permutations(run.PHASES)))
            for phase, pos, version in itertools.product(run.PHASES, range(4), run.DRIVERS):
                self.assertEqual(leaders[phase, pos, version], 3)

    def test_recording(self):
        raw = Path(__file__).with_name("local.json").read_bytes()
        data = json.loads(raw, object_pairs_hook=run.compare.unique_keys)
        samples = data["samples_ns"]
        self.assertEqual(data["samples_sha256"], run.graph.sample_digest(samples))
        self.assertEqual(data["summary"], run.summarize(samples))
        for job in run.JOBS:
            parent, edited = (samples[job][v]["changed"] for v in run.DRIVERS)
            result = data["summary"][job]["edited_vs_parent"]["changed"]
            self.assertEqual(result["wins"], sum(a < b for a, b in zip(edited, parent, strict=True)))
        samples[run.JOBS[0]]["edited"]["changed"].pop()
        with self.assertRaises(ValueError):
            run.summarize(samples)
