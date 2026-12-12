"""Keep archived hosted command hashes sensitive to changes outside the banner."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CommandReport(unittest.TestCase):
    def test_source_identity(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp)
            (copy / "bench/results").mkdir(parents=True)
            for file in ("bench/report.py", "bench/results/commands.json"):
                shutil.copyfile(root / file, copy / file)
            for source in (root / "tools").glob("*/*"):
                if source.suffix in {".oil", ".h"}:
                    dest = copy / source.relative_to(root)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, dest)

            def report():
                return subprocess.run(
                    [sys.executable, "bench/report.py", "--cli"],
                    cwd=copy, capture_output=True, text=True,
                )

            baseline = report()
            self.assertEqual(baseline.returncode, 0, baseline.stderr)
            self.assertEqual(baseline.stderr.count("archived source verified"), 4)
            path = copy / "tools/ogrep/main.oil"
            original = path.read_bytes()
            for changed in (original + b"\n", original.replace(b"0.2.0", b"0.2.1")):
                path.write_bytes(changed)
                self.assertIn("Measured program changed: ogrep", report().stderr)
            path.write_bytes(original.replace(b"0.2.0", b"0.1.0"))
            restored = report()
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertEqual(restored.stdout, baseline.stdout)
            self.assertNotIn("ogrep:", restored.stderr)
