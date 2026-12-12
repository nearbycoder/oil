"""Exercise drift detection on synthetic changes without modifying the checkout."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import catalogue

BASE = '''
fn capability() -> u64 {
    if eat("local") { 32 } else { need("network"); 512 }
}
fn runtime() -> unit {
    // builtin("phantom", 1, 1, 1024, "", "");
    let text = "inline_builtin(label, args, ret, caps)";
    builtin("print1", 1, 4, 32, "", "");
    builtin("print3", 3, 4, 32, "", "");
    builtin("write1", 1, 4, 32, "", "");
    builtin("write3", 3, 4, 32, "", "");
    inline_builtin(
        "listen", 1, 5, 544
    );
}
'''


class CatalogueTests(unittest.TestCase):
    def test_comments_literals_and_wrapping(self):
        effects, primitives = catalogue.contracts(BASE)
        self.assertEqual(effects, {32: "local", 512: "network"})
        self.assertEqual(set(primitives), {"listen", "print1", "print3", "write1", "write3"})
        self.assertEqual(primitives["listen"].mask, 544)
        self.assertEqual(primitives["listen"].returns, 5)

    def test_invalid_contracts(self):
        for old, new in [
            ("512", "32"), ("512", "33"), ("512", str(2**32)), ("544", "1024"),
            ('"listen"', '"print1"'), ('"network"', '"local"'), ("544", "mask"),
            ('"listen"', "dynamic"), ("1, 5, 544", "1, 6, 544"),
        ]:
            with self.subTest(replacement=new), self.assertRaises(ValueError):
                catalogue.contracts(BASE.replace(old, new))

    def test_check_is_read_only_and_refresh_is_idempotent(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            compiler, table, report = [root / n for n in ("oil.oil", "builtins.oil", "report.oil")]
            table.write_text("")
            report.write_text("header\n" + catalogue.BEGIN + catalogue.END + "footer\n")
            compiler.write_text(BASE)
            with patch.object(catalogue, "TOOLS", root), patch.object(catalogue, "COMPILER", compiler):
                catalogue.synchronize(write=True)
                catalogue.synchronize()
                initial = table.read_text(), report.read_text()
                compiler.write_text(BASE.replace("network", "transport")
                                    .replace("544", "32")
                                    .replace("fn runtime()", 'fn extra(){inline_builtin("new_api",0,1,0)} fn runtime()'))
                with self.assertRaisesRegex(ValueError, "Stale olint contracts"):
                    catalogue.synchronize()
                self.assertEqual(initial, (table.read_text(), report.read_text()))
                catalogue.synchronize(write=True)
                updated = table.read_text(), report.read_text()
                self.assertIn('"new_api"', updated[0])
                self.assertIn('need(missing, 512, "transport")', updated[1])
                self.assertTrue(updated[1].startswith("header\n") and updated[1].endswith("footer\n"))
                catalogue.synchronize(write=True)
                self.assertEqual(updated, (table.read_text(), report.read_text()))
                catalogue.synchronize()


if __name__ == "__main__":
    unittest.main()
