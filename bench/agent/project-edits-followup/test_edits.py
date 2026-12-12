"""Trace actual hash parents outside timing and check both failure paths."""

import contextlib
import json
import os
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from .run import BASE, CPU, compare, edits, graph, prepare, previous


class BuildHashes(unittest.TestCase):
    def test_recording(self):
        raw = Path(__file__).with_name("local.json").read_bytes()
        data = json.loads(raw, object_pairs_hook=compare.unique_keys)
        self.assertEqual(data["study"]["inputs"]["pin"], BASE)
        self.assertEqual(data["study"]["cpu"], CPU)
        self.assertEqual(data["study"]["schedule_sha256"], graph.sample_digest(list(previous.schedule())))
        self.assertEqual(data["identities"], dict(parent=18, edited=18))
        self.assertEqual(data["samples_sha256"], graph.sample_digest(data["samples_ns"]))
        self.assertEqual(data["summary"], previous.summarize(data["samples_ns"]))
        load = data["environment"]["load"]
        self.assertEqual(len(load), 1 + len(previous.SHUFFLES))
        for row in load:
            self.assertEqual(row["affinity"], [CPU])
            self.assertEqual(len(row["loadavg"]), 3)
            self.assertTrue(all(v >= 0 for v in row["loadavg"]))

    def test_hash_processes(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), patch.dict(graph.ENV):
            prepare()
            base, change, bad = (graph.Case("diamond", e) for e in ("base", "constant", "bad-constant"))
            sha = shutil.which("sha256sum", path=graph.ENV["PATH"])
            wrapper = Path("sha256sum")
            wrapper.write_text(f'''#!/bin/sh
parent=indirect
if [ "$PPID" = "$DRIVER_PID" ]; then parent=direct; fi
echo "${{1-stdin}} $parent" >> "$TMPDIR/calls"
# Return the real output even on an injected failure.
if [ -e "$TMPDIR/fail-${{1-stdin}}" ]; then
    {shlex.quote(sha)} "$@" || exit 1
    exit 17
fi
exec {shlex.quote(sha)} "$@"
''')
            wrapper.chmod(0o700)
            graph.ENV["PATH"] = tmp + os.pathsep + graph.ENV["PATH"]
            trace = Path("calls")
            keys = {v: graph.Keys() for v in edits.DRIVERS}
            for version, driver in edits.DRIVERS.items():
                launch = Path(version) / "launch"
                launch.write_text(f'#!/bin/sh\nexport DRIVER_PID=$$\nexec {shlex.quote(str(driver))} "$@"\n')
                launch.chmod(0o700)
                cache = Path(version) / "cache"
                with patch.object(edits, "DRIVERS", {version: launch}):
                    for case, phase, hashes in [
                        (base, "clean", ["stdin"]),
                        (base, "cold", ["seed", "stdin", "-"]),
                        (bad, "changed", ["seed", "stdin"]),
                        (change, "changed", ["seed", "stdin", "-"]),
                        (change, "warm", ["seed", "stdin", "stdin", "stdin"]),
                    ]:
                        trace.write_text("")
                        case.install()
                        edits.invoke(version, case, phase, None if phase == "clean" else cache, keys, base)
                        calls = [line.split() for line in trace.read_text().splitlines()]
                        self.assertEqual([arg for arg, _ in calls], hashes)
                        # Other Bash versions may optimize the parent too.
                        if phase != "clean":
                            parents = [calls[1][1]]
                            if hashes[-1] == "-":
                                parents.append(calls[-1][1])
                            print(version, case.edit, phase, *parents)
                            if version == "edited":
                                self.assertEqual(parents, ["direct"] * len(parents))

            cache = Path("edited/cache")
            entries = cache / "oproject-v1"

            def contents():
                return {p.name: p.read_bytes() for p in entries.iterdir()}

            # Fail first on an existing hit, then on a new compilation.
            before = contents()
            fresh = graph.Case("diamond", "private")
            for case, arg, message in [(change, "stdin", "cannot compute cache key"),
                                       (fresh, "-", "cannot hash compilation")]:
                case.install()
                fail = Path("fail-" + arg)
                fail.touch()
                command = ["edited/launch", "build", graph.APP, "-o", graph.IMAGE, "--cache-dir", cache]
                report = json.loads(graph.execute(command, 2))
                fail.unlink()
                self.assertEqual((report["stage"], report["message"]), ("cache", message))
                self.assertFalse(os.path.lexists(graph.IMAGE))
                self.assertEqual(contents(), before)
                if arg == "stdin":
                    self.assertNotIn("cache", report)
                else:
                    self.assertFalse(report["cache"]["hit"])
            edits.invoke("edited", fresh, "changed", cache, keys, base)
