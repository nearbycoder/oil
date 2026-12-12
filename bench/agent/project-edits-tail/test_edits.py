"""Check the recording and exercise real build failures outside timing."""

import contextlib
import json
import shlex
import shutil
import tempfile
import unittest
from collections import Counter
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from .run import BASE, CPU, compare, design, edits, graph, pooled, prepare

replay = import_module("bootstrap.tests.project-cache-replay.verify")


class Recording(unittest.TestCase):
    def test_order_balance(self):
        rows = list(design.schedule())
        for start in range(0, design.ROUNDS, edits.ROUNDS):
            counts = Counter((job, phase, i % len(edits.PHASES), pair[0])
                             for row in rows[start:start + edits.ROUNDS]
                             for i, (job, phase, pair) in enumerate(row))
            self.assertEqual(len(counts), len(design.JOBS) * len(edits.PHASES) ** 2 * len(edits.DRIVERS))
            self.assertEqual(set(counts.values()), {3})

    def test_recording(self):
        here = Path(__file__).parent
        data = json.loads((here / "local.json").read_bytes(), object_pairs_hook=compare.unique_keys)
        last = json.loads((here.parent / "project-edits-driver/local.json").read_bytes())["study"]
        study = data["study"]
        self.assertEqual(study["scripts"]["parent"], last["scripts"]["edited"])
        self.assertEqual(study["scripts"]["parent"]["cache.sh"], study["scripts"]["edited"]["cache.sh"])
        self.assertEqual(study["inputs"]["pin"], BASE)
        self.assertEqual(study["cpu"], CPU)
        self.assertEqual(study["schedule_sha256"], last["schedule_sha256"])
        self.assertEqual(study["schedule_sha256"], graph.sample_digest(list(design.schedule())))
        self.assertEqual([row["affinity"] for row in data["environment"]["load"]],
                         [[CPU]] * (len(design.SHUFFLES) + 1))
        self.assertEqual(data["identities"], dict(parent=18, edited=18))
        samples = data["samples_ns"]
        self.assertEqual(data["samples_sha256"], graph.sample_digest(samples))
        self.assertEqual(data["summary"], design.summarize(samples))
        for group in ("valid", "rejected"):
            self.assertEqual(data[group], pooled(samples, group == "rejected"))
            for result in data[group]["edited_vs_parent"].values():
                self.assertEqual(result["wins"] + result["losses"] + result["ties"], 8 * design.ROUNDS)


# Identify redirected inputs without consuming any bytes. A failing utility
# returns its real, complete answer before exiting nonzero.
MEASURE = r"""
kind=
input=$(readlink "/proc/$$/fd/0")
case ${0##*/}:${1-}:$input in
    wc:-c:*/image) kind=size ;;
    sha256sum::*/image) kind=image ;;
    sha256sum:-:*/image) kind=seal ;;
    sha256sum:oil-*:*) kind=helpers ;;
    sha256sum::*/snapshot) kind=key ;;
    sha256sum::pipe:*) kind=body ;;
esac
if [[ -n $kind ]]; then
    parent=indirect
    if [[ $PPID == "$DRIVER_PID" ]]; then parent=direct; fi
    echo "$kind $parent" >> "$MEASUREMENTS"
fi
"$REAL" "$@"
if [[ -n $kind && $kind == "$FAULT" ]]; then exit 17; fi
exit 0
"""


class Parity(unittest.TestCase):
    def exercise(self, p, version):
        for name in ("oproject", "cache.sh"):
            shutil.copyfile(edits.DRIVERS[version].with_name(name), p.driver.with_name(name))
        launch = p.work / "launch"
        replay.script(launch, f'export DRIVER_PID=$$\nexec {shlex.quote(str(p.driver))} "$@"\n')
        p.driver = launch
        trace = p.work / "measurements"
        parents = {}
        p.env.update(MEASUREMENTS=str(trace), FAULT="")
        for utility in ("wc", "sha256sum"):
            path = shlex.quote(shutil.which(utility))
            replay.script(p.work / "bin" / utility, f'REAL={path}\n' + MEASURE)

        def contents():
            return {f.name: f.read_bytes() for f in p.entries.iterdir()}

        def build(expected, cached=True, fault="", stage="build"):
            trace.write_text("")
            p.env["FAULT"] = fault
            data, image = p.call("build", cached=cached, status=2 if fault else 0, stage=stage)
            p.env["FAULT"] = ""
            calls = [row.split() for row in trace.read_text().splitlines()]
            self.assertEqual([name for name, _ in calls], expected.split())
            for name, parent in calls:
                if name in ("size", "image"):
                    self.assertEqual(parents.setdefault(name, parent), parent)
                    if version == "edited":
                        self.assertEqual(parent, "direct")
            if fault:
                self.assertNotIn("artifact", data)
            return data, image

        clean = build("image size", cached=False)
        cold, image = build("helpers key seal size")
        info = cold.pop("cache")
        self.assertFalse(info["hit"])
        self.assertEqual((cold, image), clean)
        warm = "helpers key body image size"
        self.assertEqual(build(warm), (dict(cold, cache=dict(info, hit=True)), image))
        before = contents()
        for fault, names, message in [
            ("helpers", "helpers", "cannot hash project helpers"),
            ("key", "helpers key", "cannot compute cache key"),
            ("body", "helpers key body", "cannot hash cache entry"),
            ("image", "helpers key body image", "cannot hash build output"),
            ("size", warm, "cannot measure build output"),
        ]:
            early = fault in ("helpers", "key", "body")
            data, _ = build(names, fault=fault, stage="cache" if early else "build")
            self.assertEqual(data["message"], message)
            if fault in ("helpers", "key"):
                self.assertNotIn("cache", data)
            else:
                self.assertEqual(data["cache"], dict(info, hit=not early))
            if not early:
                failed, _ = build(fault if fault == "image" else "image size", cached=False, fault=fault)
                self.assertEqual(failed["message"], message)
            self.assertEqual(contents(), before)

        # A damaged body must miss. An unsuccessful seal must leave the
        # damaged bytes in place, even if the hash output was correct.
        entry = p.entries / info["key"]
        entry.write_bytes(before[info["key"]][:-1])
        broken = contents()
        data, _ = build("helpers key body seal", fault="seal", stage="cache")
        self.assertEqual((data["message"], data["cache"]), ("cannot hash compilation", info))
        self.assertEqual(contents(), broken)
        # The driver seals and renames the repaired entry before wc runs.
        # A size failure prevents the output link but leaves a valid hit.
        data, _ = build("helpers key body seal size", fault="size")
        self.assertEqual((data["message"], data["cache"]), ("cannot measure build output", info))
        self.assertEqual(contents(), before)
        self.assertEqual(build(warm), (dict(cold, cache=dict(info, hit=True)), image))

        baseline = p.work / "before.json"
        baseline.write_text(json.dumps(p.compare("test")))
        main = p.app / replay.MAIN
        main.write_text(main.read_text().split("fn test_limit(")[0])
        stale, _ = p.call("build", status=2, stage="pack")
        self.assertNotIn("cache", stale)
        self.assertEqual(stale["message"], "opack: Oil.lock mismatch: src/main.oil")
        p.lock()
        changed = build("image size", cached=False)
        first, updated = build("helpers key seal size")
        key = first.pop("cache")
        self.assertFalse(key["hit"])
        self.assertNotEqual(key["key"], info["key"])
        self.assertEqual((first, updated), changed)
        self.assertEqual(build(warm), (dict(first, cache=dict(key, hit=True)), updated))
        for hit in (False, True):
            missing = p.compare("test", "--baseline", baseline, hit=hit, repeat=False, status=1, stage="baseline")
            self.assertNotIn("suite", missing)
            self.assertEqual(missing["baseline"], dict(ok=False, required=4, discovered=3, added=[],
                             missing=[dict(file=replay.MAIN, name="test_limit")]))
            if not hit:
                p.compare("test")
        print(p.target, version, parents)
        return clean, changed, stale, missing["baseline"]

    def test_parity(self):
        runners, _ = replay.hosts()
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), patch.dict(graph.ENV):
            prepare()
            for host, runner in runners.items():
                checks = []
                for version in edits.DRIVERS:
                    work = Path(tmp) / host / version
                    project = replay.Project(work, host, runner)
                    checks.append(self.exercise(project, version))
                self.assertEqual(*checks)
                print(f"Verified artifact measurements, failures, repair and removed tests on {host}")
