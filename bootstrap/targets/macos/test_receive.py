"""Exercise the optional SSH transport without opening a network connection."""

import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

from receive import SAMPLES, SCRIPTS, unpack


def archive(extra=(), omit=()):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name in sorted(SAMPLES | SCRIPTS | {"target-x64-0", "cases.json"}):
            if name in omit:
                continue
            item = tarfile.TarInfo("./" + name)
            content = b"[]" if name == "cases.json" else bytes.fromhex("cffaedfe0c000001")
            item.size = len(content)
            tar.addfile(item, io.BytesIO(content))
        for item in extra:
            tar.addfile(item)
    return data.getvalue()


class Receiver(unittest.TestCase):
    def test_scripts_are_not_copied(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            unpack(archive(), folder)
            self.assertEqual({f.name for f in folder.iterdir()}, SAMPLES | {"target-x64-0", "cases.json"})
            self.assertTrue(os.access(folder / "hello", os.X_OK))
            self.assertFalse(os.access(folder / "cases.json", os.X_OK))

    def test_reject_invalid_bundle(self):
        link = tarfile.TarInfo("target-x64-1")
        link.type = tarfile.SYMTYPE
        link.linkname = "hello"
        for data in (archive(omit={"stream"}), archive([link]), archive([tarfile.TarInfo("hello")]),
                     archive([tarfile.TarInfo("./unexpected")]), archive([tarfile.TarInfo("target-arm64-1")])):
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
                unpack(data, Path(tmp))

    def test_command_must_match_exactly(self):
        for request in ("", "sh", "oil-darwin-check extra", "oil-darwin-info extra"):
            result = subprocess.run([sys.executable, "-IB", "receive.py"], capture_output=True,
                                    cwd=Path(__file__).parent, env={"SSH_ORIGINAL_COMMAND": request})
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            self.assertIn(b"Only oil-darwin-info", result.stderr)


if __name__ == "__main__":
    unittest.main()
