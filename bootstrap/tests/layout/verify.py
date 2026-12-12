"""Mutate temporary copies of the real layout sources and measure actual emitters."""
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from check import check
from layout import CELL, ROOT, WORKSPACE, Compiler, Layout, LayoutError


class LayoutTests(unittest.TestCase):
    def test_byte_edges_and_reuse(self):
        m = Layout("test")
        m.cells("last cell", WORKSPACE // CELL - 1, phases="emit")
        m.packed("adjacent", WORKSPACE - CELL - 1, 1, "emit")
        m.packed("later", WORKSPACE - 1, 1, "map")
        with self.assertRaisesRegex(LayoutError, "overlaps last cell"):
            m.packed("one byte", WORKSPACE - 1, 1, "emit map")
        with self.assertRaisesRegex(LayoutError, "outside"):
            m.packed("overrun", WORKSPACE - 1, 2)

    def test_active_layouts(self):
        layouts = check()
        tables = {m.target: m.regions for m in layouts}
        linux = tables["linux"]
        self.assertEqual(linux["ELF"].end, linux["range signatures"].start)
        self.assertEqual(linux["module delimiters"].end, linux["ELF"].start)
        for target in ("linux", "macos-arm64", "macos-x64"):
            areas = tables[target]
            for name, first, end in [
                ("template decoder", 1930000, 2000000),
                ("strict template decoder", 1930000, 1942000),
                ("argument origins", 1942000, 1950192),
                ("loan pairs", 1950800, 1999952),
                ("callback receiver initials", 1950256, 1950512),
            ]:
                area = areas[name]
                self.assertEqual((area.start, area.end), (first * CELL, end * CELL), (target, name))
        self.assertEqual(linux["source and overflow probe"].end, 4_204_305)
        self.assertEqual(tables["macos-arm64"]["signed image"].end, (200000 + 1048576 + 8464) * CELL)
        self.assertEqual(tables["macos-x64"]["signed image"].end, (200000 + 2097152 + 16656) * CELL)
        self.assertEqual(tables["ocheck+olsp"]["retry length"].end, 131072)
        transfer = tables["ocheck+olsp"]["olsp transfer"]
        self.assertEqual(transfer.end - transfer.start, 163840 * CELL)
        self.assertEqual(tables["oarray discovery"]["lowered source"].end, 16000000 + 4194304)
        for cpu in ("macos-arm64", "macos-x64"):
            areas = tables[cpu]
            self.assertLessEqual(areas["packed Mach-O code"].end, areas["literal sites"].start)

    def test_source_mutations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pattern in ("oil.oil", "tools/ocheck/*.oil", "tools/olsp/*.oil", "tools/oarray/*.oil",
                            "targets/macos*/*.oil"):
                for src in ROOT.glob(pattern):
                    dest = root / src.relative_to(ROOT)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dest)
            check(root)
            # A one-cell gap is optional. Adjacency with the masks is legal
            # when every reader, writer and reset site moves together.
            for file in [root / "oil.oil", root / "tools/ocheck/checker.oil"]:
                file.write_text(file.read_text().replace("1970000", "1967384"))
            layouts = check(root)
            linux = layouts[0].regions
            self.assertEqual(linux["callback bits"].start, linux["callback masks"].end)
            for file in [root / "oil.oil", root / "tools/ocheck/checker.oil"]:
                shutil.copyfile(ROOT / file.relative_to(root), file)
            # The loan table may touch either edge of its available gap.
            file = root / "oil.oil"
            original = file.read_text()
            for start in ("1950192", "1950848"):
                file.write_text(original.replace("1950800", start))
                check(root)
            file.write_text(original)

            def mutate(path, before, after, error):
                with self.subTest(path=path, before=before, after=after[:70]):
                    file = root / path
                    original = file.read_text()
                    self.assertIn(before, original)
                    file.write_text(original.replace(before, after))
                    try:
                        with self.assertRaisesRegex(LayoutError, error):
                            check(root)
                    finally:
                        file.write_text(original)

            oil = "oil.oil"
            mutate(oil, "set(124, 0)", "set(117, 0)", "cell 117")
            mutate(oil, "set(124, 0)", "set(128, 0)", "packed text")
            mutate(oil, "set(124, 0)", "set(4194304, 0)", "outside workspace")
            mutate(oil, "let limit = 4194304;", "let limit = 4200000;", "model driver.*overlaps")
            mutate(oil, "else { 70000 })", "else { 70001 })", "overlaps template decoder")
            mutate(oil, "{ 12000 } else", "{ 12001 } else", "argument origins.*overlaps strict template")
            mutate(oil, "1718784) != 0 { 12000", "1718784) == 0 { 12000", "code: expected")
            mutate(oil, "1942000", "1941999", "argument origins.*overlaps strict template")
            mutate(oil, "1950800", "1950191", "loan pairs.*overlaps argument origins")
            mutate(oil, "1950800", "1950849", "loan pairs.*outside scratch")
            mutate(oil, "if n >= 16 ||", "if n > 16 ||", "argument: expected")
            mutate(oil, "put(argument_origins(), n,", "put(argument_origins(), add(n, 1),", "argument: expected")
            mutate(oil, "sub(d, fnbase(0)) / 7, 3", "sub(d, fnbase(0)) / 7, 4", "loan_pairs: expected")
            mutate(oil, "sub(i / 4, 1)", "sub(i / 4, 0)", "pair_row: expected")
            mutate(oil, "range(3) { put(pairs,", "range(4) { put(pairs,", "finish_body: expected")
            mutate(oil, "set(1718788, d)", "set(1718789, d)", "finish_body: expected")
            mutate(oil, "set(1718788, 0)", "set(1718789, 0)", "compile: expected")
            mutate(oil, "cell(96) == 0 && (f(9)", "cell(96) == 1 && (f(9)", "finish_body: expected")
            mutate(oil, "put(arm_path(), 512,", "put(arm_path(), 513,", "argument: expected")
            mutate(oil, "depth < 70000", "depth < 70001", "module delimiters.*outside scratch")
            mutate(oil, "1951000", "1950255", "callback masks.*overlaps pending name")
            mutate(oil, "1950256", "1950255", "callback receiver initials.*overlaps pending name")
            mutate(oil, "1951000", "1950511", "callback masks.*overlaps callback receiver initials")
            mutate(oil, "wrap_add(1950256,", "wrap_add(1950257,", "possible_receiver: expected")
            mutate(oil, "put(1950256, i, 0)", "put(1950257, i, 0)", "index_callbacks: expected")
            mutate(oil, "1990000", "1999488", "callback delimiter stack.*outside scratch")
            mutate(oil, "1994000", "1993512", "callback accumulator stack.*overlaps callback index")
            mutate(oil, "getn(1719680, slot)", "getn(1719681, slot)", "read_outcome")
            mutate(oil, "1970000", "1967383", "callback bits.*overlaps callback masks")
            mutate(oil, "getn(1970000, t / 64)", "getn(1970001, t / 64)", "call_dependency")
            mutate(oil, "parent >= 1729192", "parent >= 1729208", "arm paths.*overlaps call loans")
            mutate(oil, "cell(119) < 2048", "cell(119) < 2545", "constant rows.*outside")
            mutate(oil, "last < token(1048576)", "last <= token(1048576)", "statements")
            mutate(oil, "16000001, p", "16000002, p", "half")
            mutate(oil, "cell(72) < 8192", "cell(72) < 8233", "module descriptors.*overlaps range pairs")
            mutate(oil, "module_length(child) <= 4095", "module_length(child) <= 4101",
                   "file metadata.*overlaps import path")
            mutate(oil, "bytes_to_cells(path, 4155000, 4095)", "bytes_to_cells(path, 4155000, 4096)",
                   "copy_module_arg")
            mutate(oil, "4210000", "4204304", "model driver.*overlaps")
            mutate(oil, 'code("31c0")', 'code("' + "aa" * 35001 + '")', "largest hex template")
            mutate(oil, 'code("31c0")', 'code("' + "aa" * 6001 + '")', "exceeds strict decoder")
            mutate(oil, "fn add(", "//" + "x" * 1048576 + "\nfn add(", "compiler source too large")
            stream = "tools/ocheck/checker.oil"
            reuse = "tools/ocheck/reuse.oil"
            mutate(stream, "clear_slots(1990000, 513)", "clear_slots(1990000, 512)", "clear_request")
            mutate(stream, "clear_slots(1994000, 513)", "clear_slots(1994000, 512)", "clear_request")
            mutate(stream, "clear_slots(1719616, 128)", "clear_slots(1719616, 127)", "clear_request")
            mutate(stream, "clear_slots(1718790, 4)", "clear_slots(1718790, 2)", "clear_request")
            mutate(reuse, "REPORT: u64 = 4130400", "REPORT: u64 = 4130327", "response.*overlaps")
            mutate(stream, "wrap_mul(4145000, 8)", "wrap_mul(4130600, 8)", "zero source.*overlaps response")
            mutate(stream, "wrap_mul(4130200, 8), 1024", "wrap_mul(4130201, 8), 1024", "clear_request")
            mutate(stream, "size > 65536", "size > 121073", "retry length.*overlaps request")
            mutate(reuse, "= 20003;", "= 20002;", "SPLICE.*overlaps")
            mutate(reuse, "= 20005;", "= 20004;", "RESIZES.*overlaps")
            mutate(reuse, "= 225000;", "= 224686;", "cached source order.*overlaps cached declarations")
            mutate(reuse, "mul(end, 2097152)", "mul(end, 2097153)", "relocate_program")
            mutate(reuse, "21000 * 8", "21000 * 1", "OLD_TEXT")
            mutate(reuse, "21000 * 8", "22000 * 8", "cached tokens.*overlaps cached text")
            mutate(reuse, "= 110000;", "= 95000;", "cached declarations.*overlaps cached tokens")
            mutate(reuse, "= 1721016;", "= 1721000;", "stale body frame")
            mutate("tools/ocheck/builder.oil", "bf00000210", "bf00000110", "restart span")
            listener = "tools/olsp/checker-layout.oil"
            mutate(listener, "= 16400;", "= 16384;", "olsp progress.*overlaps")
            mutate(listener, "= 2100000;", "= 2001027;", "olsp transfer.*overlaps cycle coordinates")
            mutate(listener, "= 2100000;", "= 3933313;", "transfer must fit")
            limits = "tools/olsp/check-limits.oil"
            mutate(limits, "= 65536;", "= 65537;", "request limit")
            mutate(limits, "= 4096;", "= 0;", "invalid transfer chunk")
            mutate(limits, "+ 32768;", "+ 32769;", "capture bound")
            arrays = "tools/oarray/arrays.oil"
            mutate(arrays, "add(850000, t)", "add(830000, t)", "read prefixes.*overlaps")
            mutate(arrays, "add(1150000, t)", "add(1100000, t)", "token edits.*overlaps")
            mutate(arrays, "add(1450000,", "add(1440000,", "record shapes.*overlaps")
            mutate(arrays, "add(1451000,", "add(1450500,", "expression starts.*overlaps")
            mutate(arrays, "add(1452000,", "add(1451500,", "used shapes.*overlaps")
            mutate(arrays, "= 4130732;", "= 4130731;", "FirstBox.*overlaps")
            mutate(arrays, "= 512;", "= 256;", "shape or edit bit width")
            mac = "targets/macos/"
            mutate(mac + "runtime.oil", 'code("2f0080d2570000b4")', 'code("' + "aa" * 6001 + '")',
                   "template exceeds decoder capacity")
            mutate(mac + "literals.oil", "cell(51) < 15000", "cell(51) < 15001", "literal offsets.*overlaps")
            mutate(mac + "maps.oil", "1750000", "1750001", "first map backup.*overlaps packed Mach-O")
            mutate(mac + "maps.oil", "2150000", "2180000", "second map backup.*overlaps literal pool")
            mutate(mac + "maps.oil", "16383, 8464", "16383, 8463", "backup bound")
            mutate(mac + "maps.oil", "bound > 350000", "bound > 350002", "skipped backup")
            mutate(mac + "maps.oil", "mul(n, 8)", "mul(n, 1)", "preserve_cells")
            mutate(mac + "image.oil", "sha256(hashes, wrap_mul(pages, 32), 272)",
                   "sha256(hashes, wrap_mul(pages, 32), 271)", "identify")
            for guard in ("p < 1048576", "end <= 1048576", "p <= 1048574", "p <= 1048572"):
                mutate(mac + "prepare.oil", guard, guard + "1", "emission guard")


@unittest.skipUnless(platform.system() == "Linux" and platform.machine() in ("x86_64", "aarch64"),
                     "runtime probes require a Linux seed host")
class EmitterTests(unittest.TestCase):
    def test_measured_sizes(self):
        host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
        c = Compiler(ROOT)
        layouts = check()
        tables = {m.target: m.regions for m in layouts}
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            stage = d / "stage"

            def run(*args, source=b"", status=0):
                process = subprocess.run(args, cwd=ROOT, input=source, capture_output=True, timeout=60)
                self.assertEqual(process.returncode, status, (args, process.stdout[:128], process.stderr[:256]))
                return process

            run(f"seeds/oil-linux-{host}", "build", "oil.oil", "-o", stage, "--target", f"linux-{host}")
            run(stage, "build", "tools/ocheck/prepare.oil", "-o", d / "prepare")
            shared = d / "shared.oil"
            shared.write_bytes(run(d / "prepare", source=c.source.raw.encode()).stdout)
            run(stage, "build", shared, "tools/ocheck/single.oil", "tools/ocheck/oneshot.oil",
                HERE / "linux.oil", "-o", d / "linux")
            for arch in ("x64", "arm64"):
                prefix, names, count = map(int, run(d / "linux", arch).stdout.split())
                self.assertEqual((names, count), (sum(map(len, c.builtins)), len(c.builtins)))
                area = tables["linux"]["runtime before imports"]
                self.assertTrue(0 < prefix <= area.end - area.start, (arch, prefix, area))
                print(f"linux-{arch} prefix {prefix} bytes, {count} builtin names in {names} bytes")
            for mode, count in [("ordinary", c.capacity), ("strict", c.strict_capacity)]:
                fit = run(d / "linux", mode, "a" * count)
                self.assertEqual(list(map(int, fit.stdout.split())), [8 + count // 2, 42])
                fail = run(d / "linux", mode, "a" * (count + 1), status=2)
                self.assertIn(b"instruction template too large", fail.stderr)
                self.assertEqual(fail.stdout, b"")
                print(f"Verified {mode} decoder fit and rejection above {count} cells")

            mac = Path("targets/macos")
            run(stage, "build", mac / "prepare.oil", "-o", d / "mac-prepare")
            before, after, driver = [d / name for name in ("before.oil", "after.oil", "driver.oil")]
            run(d / "mac-prepare", "oil.oil", before, after, mac / "macho.oil", driver)
            parts = [mac / f"{name}.oil" for name in ("sha256", "image", "stat", "redirect", "runtime")]
            run(stage, "build", before, mac / "literals.oil", after, *parts, driver,
                HERE / "darwin.oil", "-o", d / "darwin")
            tiny = run(d / "darwin", source=b"fn main()->unit{}")
            prefix, names, count, site, end, saved = map(int, tiny.stdout.split())
            self.assertTrue(0 < site == saved < prefix < end <= 32768)
            self.assertTrue(0 < count <= names <= c.text - c.names)
            print(f"macos-arm64 prefix {prefix} bytes, {count} builtin names in {names} bytes")
            # No write beyond the last available byte, including an
            # instruction or template that starts in bounds but cannot fit.
            for path in ("byte", "template", "half", "word"):
                fit = run(d / "darwin", path, "0")
                self.assertEqual(fit.stdout, b"1048576\n")
                fail = run(d / "darwin", path, "1", status=2)
                self.assertIn(b"macOS code too large", fail.stderr)
                self.assertEqual(fail.stdout, b"")
            large = b"fn main()->unit{" + b"for i in range(0){};" * 40000 + b"}"
            failure = run(d / "darwin", source=large, status=2)
            self.assertIn(b"macOS code too large", failure.stderr)
            self.assertEqual(list(map(int, failure.stdout.split())), [prefix, names, count, site])
            print("Verified Darwin emitter boundaries and rejection before literal relocation")


if __name__ == "__main__":
    unittest.main()
