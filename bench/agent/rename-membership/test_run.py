"""Fast checks of the retained design and arithmetic without a guest emulator."""

from collections import Counter
from itertools import permutations, product
import json
from pathlib import Path
import unittest

from bench.gaps import paired_wall
from . import run


class Recording(unittest.TestCase):
    def test_balance(self):
        for block in run.schedule():
            orders = Counter(tuple(job for job, _ in row) for row in block)
            self.assertEqual(orders, {order: 2 for order in permutations(run.JOBS)})
            positions = Counter((i, job, lead) for row in block for i, (job, lead) in enumerate(row))
            self.assertEqual(positions, dict.fromkeys(product(range(4), run.JOBS, range(2)), 6))

    def test_recording(self):
        path = Path(__file__).with_name("local.json")
        data = json.loads(path.read_bytes(), object_pairs_hook=run.unique_keys)
        blocks = run.schedule()
        self.assertEqual(data["design"]["schedule_sha256"], run.digest(blocks))
        samples = data["samples_ns"]
        self.assertEqual(data["samples_sha256"], run.digest(samples))
        self.assertEqual(data["summary"], run.summarize(samples, blocks))
        for job, pairs in samples.items():
            # Cross-check direction and both interval endpoints with the
            # general CLI suite, passing integer nanoseconds throughout.
            result = paired_wall([[c] for _, c in pairs], [[p] for p, _ in pairs])
            row = data["summary"][job]
            self.assertEqual(result["losses"], row["slower"])
            self.assertEqual(result["median_ms"] / 1e6, row["median_ms"])
            self.assertEqual([x / 1e6 for x in result["interval_95_ms"]], row["interval95_ms"])

    def test_reject_incomplete_or_invalid_pairs(self):
        blocks = run.schedule()
        samples = {key: [[1, 2] for block in blocks for _ in block] for key in run.JOBS}
        for bad in ([], [[1]], [[True, 2]], [[0, 2]], [[1, -1]], [[1, 2, 3]]):
            with self.subTest(bad=bad), self.assertRaises(AssertionError):
                run.summarize({**samples, "warm/edit": samples["warm/edit"][:-1] + bad}, blocks)
