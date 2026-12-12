"""Check the saved comparison, pair ordering and process counts offline."""

import contextlib
import itertools
import json
import os
import shlex
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from . import run
from .run import edits, graph


class BuildKeys(unittest.TestCase):
    def test_balance(self):
        rows = list(run.schedule())
        self.assertEqual(len(rows), run.ROUNDS)
        for job in run.JOBS:
            for start in range(0, run.ROUNDS, edits.ROUNDS):
                orders, leaders = Counter(), Counter()
                for row in rows[start:start + edits.ROUNDS]:
                    pairs = [(p, v) for j, p, v in row if j == job]
                    orders[tuple(p for p, _ in pairs)] += 1
                    for position, (phase, versions) in enumerate(pairs):
                        self.assertCountEqual(versions, edits.DRIVERS)
                        leaders[phase, position, versions[0]] += 1
                self.assertEqual(orders, Counter(itertools.permutations(edits.PHASES)))
                for key in itertools.product(edits.PHASES, range(4), edits.DRIVERS):
                    self.assertEqual(leaders[key], 3)

    def test_recording(self):
        raw = Path(__file__).with_name("local.json").read_bytes()
        data = json.loads(raw, object_pairs_hook=run.compare.unique_keys)
        self.assertEqual(data["study"]["inputs"]["pin"], run.BASE)
        self.assertEqual(data["study"]["cpu"], run.CPU)
        self.assertEqual(data["study"]["schedule_sha256"], graph.sample_digest(list(run.schedule())))
        samples = data["samples_ns"]
        self.assertEqual(data["samples_sha256"], graph.sample_digest(samples))
        self.assertEqual(data["summary"], run.summarize(samples))
        for job in run.JOBS:
            name, edit = job.split("/")
            record = data["audit"][name][edit]
            self.assertEqual("failure" in record, edit.startswith("bad-"))
            for phase in edits.PHASES:
                before, after = (samples[job][v][phase] for v in ("parent", "edited"))
                paired = data["summary"][job]["edited_vs_parent"][phase]
                self.assertEqual(paired["wins"], sum(a < b for a, b in zip(after, before, strict=True)))
        samples[run.JOBS[-1]]["edited"]["warm"].pop()
        with self.assertRaises(ValueError):
            run.summarize(samples)

    def test_hash_commands(self):
        # Observe real invocations separately so instrumentation is never timed.
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), patch.dict(graph.ENV):
            with patch.multiple(edits, PARENT=run.BASE, CPU=run.CPU):
                edits.prepare()
            base, change, bad = (graph.Case("diamond", edit) for edit in ("base", "constant", "bad-constant"))
            sha = shutil.which("sha256sum", path=graph.ENV["PATH"])
            wrapper = Path("sha256sum")
            wrapper.write_text(f'''#!/bin/sh
echo "${{1-stdin}}" >> "$TMPDIR/calls"
if [ "$#" = 0 ] && [ -e "$TMPDIR/fail" ]; then exit 1; fi
exec {shlex.quote(sha)} "$@"
''')
            wrapper.chmod(0o700)
            graph.ENV["PATH"] = tmp + os.pathsep + graph.ENV["PATH"]
            trace = Path("calls")
            keys = {v: graph.Keys() for v in edits.DRIVERS}
            for version in edits.DRIVERS:
                cache = Path(version) / "cache"
                lookup = ["seed", "stdin"] if version == "edited" else ["seed", "snapshot", "stdin"]
                cold = ["seed" if version == "edited" else "snapshot", "stdin"]
                for case, phase, expected in [
                    (base, "clean", ["stdin"]),
                    (base, "cold", [*cold, "-"]),
                    (change, "changed", [*lookup, "-"]),
                    (change, "warm", [*lookup, "stdin", "stdin"]),
                    (bad, "changed", lookup),
                ]:
                    trace.write_text("")
                    case.install()
                    edits.invoke(version, case, phase, None if phase == "clean" else cache, keys, base)
                    self.assertEqual(trace.read_text().splitlines(), expected, (version, phase))

            # A failed key hash must also stop an otherwise warm build.
            change.install()
            Path("fail").touch()
            command = [edits.DRIVERS["edited"], "build", graph.APP, "-o", graph.IMAGE,
                       "--cache-dir", Path("edited/cache")]
            report = json.loads(graph.execute(command, 2))
            self.assertEqual(report["stage"], "cache")
            self.assertEqual(report["message"], "cannot compute cache key")
            self.assertNotIn("cache", report)
            self.assertFalse(os.path.lexists(graph.IMAGE))
