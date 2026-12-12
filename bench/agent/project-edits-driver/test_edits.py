"""Check the timing record and exercise the copy and checksum commands outside timing."""

import contextlib
import json
import os
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from .run import BASE, CPU, compare, design, edits, graph, pooled, prepare


class Driver(unittest.TestCase):
    def test_recording(self):
        data = json.loads(Path(__file__).with_name("local.json").read_bytes(),
                          object_pairs_hook=compare.unique_keys)
        previous = Path(__file__).parents[1] / "project-edits-followup/local.json"
        study = json.loads(previous.read_bytes(), object_pairs_hook=compare.unique_keys)["study"]
        self.assertEqual(data["study"]["scripts"]["parent"], study["scripts"]["edited"])
        self.assertEqual(data["study"]["schedule_sha256"], study["schedule_sha256"])
        self.assertEqual(data["study"]["inputs"]["pin"], BASE)
        self.assertEqual(data["study"]["schedule_sha256"], graph.sample_digest(list(design.schedule())))
        self.assertEqual(data["identities"], dict(parent=18, edited=18))
        self.assertEqual([r["affinity"] for r in data["environment"]["load"]],
                         [[CPU]] * (len(design.SHUFFLES) + 1))
        samples = data["samples_ns"]
        self.assertEqual(data["samples_sha256"], graph.sample_digest(samples))
        self.assertEqual(data["summary"], design.summarize(samples))
        for group in ("valid", "rejected"):
            self.assertEqual(data[group], pooled(samples, group == "rejected"))
            result = data[group]["edited_vs_parent"]["changed"]
            self.assertEqual(result["wins"] + result["losses"] + result["ties"], 8 * design.ROUNDS)

    def test_copies_and_hashes(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), patch.dict(graph.ENV):
            prepare()
            base, change, bad = (graph.Case("diamond", e) for e in ("base", "constant", "bad-constant"))
            cp, sha = (shlex.quote(shutil.which(n, path=graph.ENV["PATH"])) for n in ("cp", "sha256sum"))
            Path("cp").write_text(f'''#!/bin/bash
set -eu
sources=("${{@:1:$#-1}}")
echo "cp ${{sources[*]##*/}}" >> "$TMPDIR/calls"
{cp} "$@"
# Even a completed copy cannot be trusted after a nonzero exit.
if [[ $# -ge 3 && $1 == */oil-linux-x64 ]]; then
    if [[ -f $TMPDIR/fail-copy ]]; then exit 17; fi
    if [[ -f $TMPDIR/damage ]]; then printf '#!/bin/sh\\nexit 32\\n' > "${{!#}}/opack"; fi
fi
''')
            Path("sha256sum").write_text(f'''#!/bin/bash
echo "sha ${{1-stdin}}" >> "$TMPDIR/calls"
{sha} "$@" || exit 1
if [[ $1 == oil-linux-x64 && -f $TMPDIR/fail-hash ]]; then exit 17; fi
exit 0
''')
            for wrapper in ("cp", "sha256sum"):
                Path(wrapper).chmod(0o700)
            graph.ENV["PATH"] = tmp + os.pathsep + graph.ENV["PATH"]
            trace = Path("calls")
            keys = {v: graph.Keys() for v in edits.DRIVERS}
            for version in edits.DRIVERS:
                cache = Path(version) / "cache"
                before = version == "parent"
                compiler = "cp oil-linux-x64"
                helper = "sha seed" if before else "sha oil-linux-x64"
                copies = [compiler, "cp opack"] if before else [compiler + " opack"]
                for case, phase, calls in [
                    (base, "clean", ["sha stdin"]),
                    (base, "cold", [compiler, helper, "sha stdin", "cp opack", "sha -"]),
                    (bad, "changed", [*copies, helper, "sha stdin"]),
                    (change, "changed", [*copies, helper, "sha stdin", "sha -"]),
                    (change, "warm", [*copies, helper, "sha stdin", "sha stdin", "sha stdin"]),
                ]:
                    trace.write_text("")
                    case.install()
                    edits.invoke(version, case, phase, None if phase == "clean" else cache, keys, base)
                    self.assertEqual(trace.read_text().splitlines(), calls, (version, phase))

            cache = Path("edited/cache")
            entries = cache / "oproject-v1"
            driver = edits.DRIVERS["edited"]
            command = [driver, "build", graph.APP, "-o", graph.IMAGE, "--cache-dir", cache]

            def contents():
                return {p.name: p.read_bytes() for p in entries.iterdir()}

            before = contents()
            for fault, message in [("fail-copy", "cannot copy project tools"),
                                   ("fail-hash", "cannot hash project helpers")]:
                Path(fault).touch()
                report = json.loads(graph.execute(command, 2))
                Path(fault).unlink()
                self.assertEqual((report["stage"], report["message"]), ("cache", message))
                self.assertNotIn("cache", report)
                self.assertFalse(os.path.lexists(graph.IMAGE))
                self.assertEqual(contents(), before)

            # Only the private helper is damaged. It must be rejected before
            # execution, rebuilt and hashed again, yielding the same build hit.
            Path("damage").touch()
            trace.write_text("")
            edits.invoke("edited", change, "warm", cache, keys, base)
            Path("damage").unlink()
            self.assertEqual(trace.read_text().splitlines().count("sha oil-linux-x64"), 2)
            self.assertEqual(contents(), before)

            # Cached tests require the complete pair of helpers. Losing the
            # second one must not leave an unverified first copy in the way.
            test = [driver, "test", graph.APP, "--cache-dir", cache]
            first = json.loads(graph.execute(test, 1))
            info = first.pop("cache")
            self.assertFalse(info["hit"])
            self.assertEqual(first, change.expected("full"))
            for missing in (False, True):
                if missing:
                    (entries / "suite").unlink()
                trace.write_text("")
                warm = json.loads(graph.execute(test, 1))
                self.assertEqual(warm, dict(first, cache=dict(info, hit=True)))
                self.assertEqual(trace.read_text().splitlines()[0],
                                 "cp oil-linux-x64" if missing else "cp oil-linux-x64 opack suite")
