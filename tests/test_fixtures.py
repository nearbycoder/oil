import tempfile
import unittest
from pathlib import Path

from bench.fixtures import normalize, prepare


class Fixtures(unittest.TestCase):
    def test_tree(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            prepare(
                root,
                {
                    "files": {"sub/data": "abc"},
                    "dirs": ["empty"],
                    "sparse": {"gap": 1048576},
                    "hardlinks": {"copy": "sub/data"},
                    "symlinks": {"sub/link": "../copy"},
                },
            )
            self.assertTrue((root / "sub/link").samefile(root / "sub/data"))
            self.assertEqual((root / "gap").stat().st_size, 1048576)
            self.assertTrue((root / "empty").is_dir())
            with self.assertRaises(ValueError):
                prepare(root, {"files": {"../outside": "no"}})
            with self.assertRaises(ValueError):
                prepare(root, {"symlinks": {"link": "../outside"}})

    def test_paths(self):
        self.assertEqual(normalize(b"a\0b\0", "nul"), normalize(b"b\0a\0", "nul"))
        for other in (b"a\nb", b"b\nb\na\n", b"b\na\n\n"):
            self.assertNotEqual(normalize(b"a\nb\n", "lines"), normalize(other, "lines"))
        self.assertNotEqual(normalize(b"a\nb\n"), normalize(b"b\na\n"))
