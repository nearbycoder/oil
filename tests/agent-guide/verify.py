#!/usr/bin/env python3
"""Run the native AGENTS.md and llms.txt examples from the repository root."""

import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import unittest


class AgentGuide(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)

    def run_block(self, shell, script):
        run = subprocess.run(
            [shell, "-eu", "-c", script],
            env={**os.environ, "TMPDIR": str(self.tmp)},
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout.splitlines()

    def example(self, shell):
        guide = Path("AGENTS.md").read_text(encoding="utf-8")
        blocks = re.findall(rf"^```{shell}\n(.*?)^```$", guide, re.MULTILINE | re.DOTALL)
        self.assertEqual(len(blocks), 1, f"Expected one {shell} example in AGENTS.md")
        return self.run_block(shell, blocks[0])

    def verify_program(self, lines):
        check, output = lines
        report = json.loads(check)
        self.assertEqual(report["schema"], "oil.check.v1")
        self.assertIs(report["ok"], True)
        self.assertEqual(report["diagnostics"], [])
        self.assertEqual(output, "42")

    def test_first_program(self):
        self.verify_program(self.example("sh"))

    @unittest.skipUnless(sys.platform == "linux", "Linux and PE compiler comparison")
    def test_readme_example(self):
        readme = Path("README.md").read_text(encoding="utf-8")
        program = readme.split("```oil\n", 1)[1].split("```", 1)[0]
        source = self.tmp / "average.oil"
        source.write_text(program, encoding="utf-8")
        unguarded = self.tmp / "invalid.oil"
        unguarded.write_text(program.replace("requests == 0", "total == 0"), encoding="utf-8")
        arch = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
        linux = Path("bootstrap/seeds/oil-linux-" + arch)
        pe = self.tmp / "oil-pe"
        windows = Path("bootstrap/targets/windows")
        sources = [windows / (name + ".oil") for name in
                   ("source", "expressions", "statements", "pe", "x64", "main")]
        subprocess.run([linux, "build", *sources, "-o", pe], check=True, timeout=30)
        for compiler, name in ((linux, "average"), (pe, "average.exe")):
            with self.subTest(compiler=compiler):
                output = self.tmp / name
                subprocess.run([compiler, "build", source, "-o", output], check=True, timeout=15)
                if compiler == linux:
                    self.assertEqual(subprocess.check_output([output], timeout=5), b"128\n")
                else:
                    self.assertEqual(output.read_bytes()[:2], b"MZ")
                run = subprocess.run([compiler, "check", "--json", unguarded],
                                     capture_output=True, timeout=15)
                self.assertEqual(run.returncode, 2)
                diagnostic, = json.loads(run.stdout)["diagnostics"]
                self.assertEqual(diagnostic["message"], "possible division by zero")
                self.assertEqual(diagnostic["byte"], unguarded.read_bytes().index(b"/"))

    @unittest.skipUnless(sys.platform == "linux", "Linux seed guide")
    def test_linux_quick_start(self):
        guide = Path("llms.txt").read_text(encoding="utf-8")
        # Each example has to work in a fresh shell with an empty scratch path.
        blocks = re.findall(r"^    \(\n.*?^    \)$", guide, re.MULTILINE | re.DOTALL)
        self.assertEqual(len(blocks), 2)
        self.verify_program(self.run_block("sh", blocks[0]))
        language, profile, allowed, binary = map(json.loads, self.run_block("sh", blocks[1]))
        self.assertEqual(language["schema"], "oil.profile.language.v1")
        self.assertEqual(language, json.loads(Path("bootstrap/agent/profile/language.json").read_bytes()))
        for report in (profile, allowed, binary):
            self.assertIs(report["ok"], True)
        self.assertEqual(profile["schema"], "oil.profile.v1")
        self.assertEqual(binary["schema"], "oil.describe.v1")
        self.assertEqual(profile["builtins"], binary["builtins"])
        (signature,) = profile["builtins"]
        self.assertEqual(signature["name"], "packed_read")
        self.assertIn(signature, allowed["builtins"])

    def test_checked_array_recipes(self):
        guide = Path("llms.txt").read_text(encoding="utf-8")
        section = guide.split("Native immutable arrays", 1)[1].split("\nText and binary data", 1)[0]
        snippets = "\n".join(line for line in section.splitlines() if line.startswith("    "))
        source = self.tmp / "arrays.oil"
        image = self.tmp / "arrays"
        source.write_text(snippets + """
fn main() -> unit needs { stdout } {
    print(answer());
    match choose(2) { ok(n) { print(n) } err(i) { write("miss "); print(i) } };
    let a = [10, 41];
    for i in range(3) {
        match revise(a, i) {
            ok(b) { write(b[0]); write(" "); print(b[1]) }
            err(index) { write("miss "); print(index) }
        }
    };
    print(a[1])
}
""", encoding="utf-8")
        target = {("Linux", "x86_64"): "linux-x64", ("Linux", "aarch64"): "linux-arm64",
                  ("Darwin", "arm64"): "macos-arm64"}[platform.system(), platform.machine()]
        subprocess.run([f"bootstrap/seeds/oil-{target}", "build", "--must-use", "--strict-borrows",
                        source, "-o", image], check=True, timeout=15)
        self.assertEqual(subprocess.check_output([image], timeout=5),
                         b"42\nmiss 2\n11 41\n10 42\nmiss 2\n41\n")

    def test_locked_project(self):
        impact, deps, after = map(json.loads, self.example("bash"))
        for report in (impact, deps):
            self.assertEqual(report["schema"], "oil.agent.v1")
            self.assertIs(report["ok"], True)
            self.assertIs(report["context"]["ok"], True)
        self.assertTrue(impact["snapshot"])
        self.assertEqual(impact["snapshot"], deps["snapshot"])
        self.assertEqual(impact["context"]["files"], deps["context"]["files"])
        self.assertEqual(impact["context"]["root"], "Receipt")
        self.assertEqual(deps["context"]["mode"], "deps")
        self.assertEqual(deps["context"]["cursor"]["name"], "order")

        (baseline,) = self.tmp.rglob("*.json")
        before = json.loads(baseline.read_bytes())
        for report in (before, after):
            self.assertEqual(report["schema"], "oil.project.v1")
            self.assertIs(report["locked"], True)
            self.assertIs(report["ok"], True)
            self.assertIs(report["suite"]["ok"], True)
            self.assertEqual(report["suite"]["failed"], 0)
            self.assertEqual(report["suite"]["passed"], len(report["suite"]["tests"]))
        tests = before["suite"]["tests"]
        self.assertTrue(tests)
        self.assertEqual(after["suite"]["tests"], tests)
        self.assertIn("baseline", after)
        self.assertEqual(after["baseline"], {
            "ok": True, "required": len(tests), "discovered": len(tests),
            "missing": [], "added": [],
        })


if __name__ == "__main__":
    unittest.main()
