"""Mutate temporary copies of the real layout sources and measure actual emitters."""
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from check import check
from layout import CELL, ROOT, WORKSPACE, Compiler, Layout, LayoutError

ALL_PAIRS = (0x7F3F1F0F07030100, 0x07FF03FF01FF00FF, 0x7FFF3FFF1FFF0FFF)
EDGE = "fn edge(a:slice,b:slice,i:u64)->result needs{native}{borrow r=a;slice_put(b,i,1)}"
EVENT = "enum Event{A(u64),B(u64),C(u64),D(u64),E(u64),F(u64),G(u64),H(slice)}"
TAG = 1 << 58
PARAM = 1 << 26
UNKNOWN_OUTPUT = (1 << 24) | (1 << 22) | 3


def capture_header(local, incoming, mode=0):
    return 10 | (local << 8) | (incoming << 34) | (mode << 60)


def pick(i):
    return f"fn pick{i}(b:bool,u:slice,v:slice)->slice{{if b{{u}}else{{v}}}}"


def interval(low, high):
    return (1 << 52) | (low << 26) | high


def copy_row(dest, source, count):
    return (count << 8) | 5, dest, source


def byte_entry(at, value):
    return ((at + 1) << 8) | value


def root_words(copy=(0, 42, 42), *, second=(0, 42, 42), fill=(0, 0), recent=(), bounds=(42, 42), incoming=0):
    # Inactive store and capture payloads can outlive their tags. The
    # loop count and expression are zero after a complete traversal.
    return [*copy, *second, 0, 0, *fill, *recent, *([0] * (3 - len(recent))), *bounds, incoming]


def wrapper(view):
    params = ",".join(f"p{i}:slice" for i in range(16))
    return f"fn wrap({params})->Event{{Event.H({view})}}"


def paired_row(pairs, readers, writers, index, param=0, *, incomplete=False):
    # Independently scatter the 64 fact bits into the complement of
    # the pair matrix, skipping the low byte reserved for store kinds.
    facts = 1 | (index << 1) | (param << 26) | (incomplete << 31) | (readers << 32) | (writers << 48)
    row = list(pairs)
    for bit in range(8, 192):
        word, shift = divmod(bit, 64)
        if not ALL_PAIRS[word] & (1 << shift):
            row[word] |= (facts & 1) << shift
            facts >>= 1
    return tuple(row)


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
        for target, areas in tables.items():
            for name, first, end in [
                ("cleanup state", 547200, 547202),
                ("cleanup rows", 547202, 547778),
                ("cleanup origins", 547778, 547842),
                ("cleanup keys", 547842, 547906),
                ("interpolation stack", 4193600, 4194113),
                ("field loan pairs", 549536, 549664),
                ("region state", 1598600, 1598608),
                ("region keys", 1598620, 1598684),
                ("region call arguments", 1598700, 1599212),
                ("region entries", 1599212, 1599980),
                ("symbolic locals", 1719880, 1719944),
                ("alias state", 1719944, 1719947),
                ("alias expressions", 1729220, 1730000),
                ("first loan summary descriptor", 1718788, 1718789),
                ("current loan fact", 1718794, 1718795),
                ("live loan count", 1718795, 1718796),
                ("decoded literal length", 1718796, 1718797),
                ("checked profile", 1718797, 1718798),
                ("nested view cursors", 1718798, 1718800),
                ("capture header", 1718812, 1718813),
                ("local facts", 1719744, 1719808),
                ("loan spans", 1719808, 1719872),
                ("call loans", 1927200, 1928736),
            ]:
                area = areas[name]
                self.assertEqual((area.start, area.end), (first * CELL, end * CELL), (target, name))
                self.assertIn("emit", area.phases)
        for target in ("linux", "macos-arm64", "macos-x64", "ocheck+olsp"):
            areas = tables[target]
            for name, first, end in [
                ("template decoder", 1930000, 2000000),
                ("strict template decoder", 1930000, 1942000),
                ("argument origins", 1942000, 1950192),
                ("extended store state", 1950193, 1950200),
                ("store and window arena", 1950200, 1950799),
                ("loan pairs", 1950800, 1999952),
                ("callback receiver initials", 1950256, 1950512),
            ]:
                area = areas[name]
                self.assertEqual((area.start, area.end), (first * CELL, end * CELL), (target, name))
                if name in ("extended store state", "store and window arena"):
                    self.assertEqual(area.phases, {"strict"})
        self.assertEqual(linux["source and overflow probe"].end, 4_204_305)
        self.assertEqual(tables["macos-arm64"]["signed image"].end, (200000 + 1048576 + 8464) * CELL)
        self.assertEqual(tables["macos-x64"]["signed image"].end, (200000 + 2097152 + 16656) * CELL)
        self.assertEqual(tables["ocheck+olsp"]["retry length"].end, 131072)
        self.assertEqual(tables["ocheck+olsp"]["OLD_FIRST"].start, 20006 * CELL)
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
            for start in ("1950799", "1950848"):
                file.write_text(original.replace("1950800", start))
                check(root)
            file.write_text(original.replace("1950799", "1950800"))
            linux = check(root)[0].regions
            self.assertEqual(linux["store and window arena"].end, linux["loan pairs"].start)
            # Move the loan stack up against the symbolic locals.
            file.write_text(original.replace("1719808", "1719816"))
            linux = check(root)[0].regions
            self.assertEqual(linux["loan spans"].end, linux["symbolic locals"].start)
            file.write_text(original.replace("549536", "549873"))
            linux = check(root)[0].regions
            self.assertEqual(linux["field loan pairs"].end, linux["tokens and trailing map rows"].start)
            file.write_text(original)

            def mutate(path, before, after, error, *, fn=None):
                with self.subTest(path=path, fn=fn, before=before, after=after[:70]):
                    file = root / path
                    original = file.read_text()
                    start, end = 0, len(original)
                    if fn:
                        # Several consumers share the exact same expression.
                        # Changing them together can mask a missing anchor.
                        start = original.index(f"fn {fn}(")
                        end = original.index("\n}", start)
                    body = original[start:end]
                    self.assertIn(before, body)
                    file.write_text(original[:start] + body.replace(before, after) + original[end:])
                    try:
                        with self.assertRaisesRegex(LayoutError, error):
                            check(root)
                    finally:
                        file.write_text(original)

            oil = "oil.oil"
            # Both pools can end exactly at their neighbor. A partially
            # moved producer or consumer must also fail with room to spare.
            mutate(oil, "1719808", "1719817", "symbolic locals.*overlaps loan spans")
            mutate(oil, "1719880", "1719881", "alias state.*overlaps symbolic locals")
            mutate(oil, "1729220", "1729207", "alias expressions.*overlaps parser frames")
            mutate(oil, "1598620", "1598607", "region keys.*overlaps region state")
            mutate(oil, "1598700", "1598683", "region call arguments.*overlaps region keys")
            mutate(oil, "1598700", "1598701", "region entries.*overlaps region call arguments")
            mutate(oil, "1599980", "1600001", "region entries.*overlaps functions")
            mutate(oil, "offset < 512", "offset < 511", "partial region argument", fn="region_arguments")
            mutate(oil, "1599980", "1599979", "partial region argument row or entry")
            for fn, old, new in [
                ("enum_instance", "cell(97) < 256", "cell(97) <= 256"),
                ("enum_instance", "put(548256, cell(97)", "put(548255, cell(97)"),
                ("header", "set(547201, 0)", "set(547202, 0)"),
                ("cleanup_row", "mul(i, 9)", "mul(i, 10)"),
                ("register_cleanup", "cell(547200) < 64", "cell(547200) <= 64"),
                ("register_cleanup", "add(slot, words) <= 64", "add(slot, words) <= 65"),
                ("register_cleanup", "put(547778,", "put(547779,"),
                ("replay_cleanup", "getn(547842,", "getn(547843,"),
                ("lex_span", "cell(4193600) < 4194112", "cell(4193600) <= 4194112"),
                ("lex_text", "dec(4193600)", "dec(4193601)"),
                ("transfer_range", "lo > 33554432", "lo >= 33554432"),
                ("transfer_range", "hi > 33554432", "hi >= 33554432"),
                ("transfer_range", "mul(low, 67108864)", "mul(low, 33554432)"),
                ("transfer_interval", "x < 9007199254740992", "x <= 9007199254740992"),
                ("transfer_low", "x / 67108864", "x / 33554432"),
                ("transfer_high", "x & 67108863", "x & 33554431"),
                ("position_fact", "transfer_interval(cell(1718794))", "false"),
                ("transfer_operand", "transfer_range(lo, hi)", "transfer_range(hi, lo)"),
                ("transfer_address", "let base = getn(args, sub(param, 1))", "let base = getn(args, param)"),
                ("transfer_address", "param > 16", "param >= 16"),
                ("transfer_address", "transfer_high(base), delta", "transfer_low(base), delta"),
                ("remember_transfer", "9223372036854775808", "4611686018427387904"),
                ("helper_transfer", "header >= 9223372036854775808", "header > 9223372036854775808"),
                ("transfer_write", "mul(sub(end, lo), scale)", "mul(sub(end, hi), scale)"),
                ("alias_formal", "68719476736", "64424509440"),
                ("header", "set(1719946, cell(1719945))", "set(1719945, cell(1719946))"),
                ("header", "put(1719880, i,", "put(1719880, add(i, 1),"),
                ("read_name", "getn(1719880,", "getn(1719881,"),
                ("statements", "put(1719880, slot,", "put(1719880, cell(7),"),
                ("variant_arm", "put(1719880, slot, payload)", "put(1719880, slot, ref)"),
                ("alias_pointer", "p >= 1729220", "p > 1729220"),
                ("alias_pointer", "p <= 1729995", "p <= 1729996"),
                ("alias_reserve", "add(p, n) > 1730000", "add(p, n) >= 1730000"),
                ("alias_reserve", "set(1719946, add(p, n))", "set(1719945, add(p, n))"),
                ("alias_node", "alias_reserve(5)", "alias_reserve(4)"),
                ("alias_node", "put(p, 4, window)", "put(p, 5, window)"),
                ("alias_node", "536870912", "268435456"),
                ("alias_argument", "alias_reserve(count)", "alias_reserve(1)"),
                ("resolve_alias", "getn(p, 4)", "getn(p, 5)"),
                ("resolve_alias", "input >= 1730000", "input > 1730000"),
                ("finish_body", "save(9, 132)", "save(9, 130)"),
                ("finish_body", "set(1719945, cell(1719946))", "set(1719945, cell(1719945))"),
                ("argument", "tag == 132", "tag == 131"),
                ("emit_known", "cell(loan_pairs(d)) == 132", "cell(loan_pairs(d)) == 130"),
                ("loops", "set(argument_origins(), if param", "put(argument_origins(), 1, if param"),
                ("loop_start", "put(argument_origins(), 1,", "put(argument_origins(), 0,"),
                ("loop_start", "put(argument_origins(), 2,", "put(argument_origins(), 1,"),
                ("fold_address", "getn(argument_origins(), 2)", "getn(argument_origins(), 1)"),
                ("fold_address", "getn(argument_origins(), 1)", "cell(argument_origins())"),
                ("repeat_output", "cell(argument_origins())", "getn(argument_origins(), 1)"),
                ("region_contract", "set(1598600, name)", "set(1598600, first)"),
                ("header", "set(1598602, add(cell(1598601), 3))", "set(1598602, add(cell(1598601), 2))"),
                ("header", "set(1598604, 0)", "set(1598603, 0)"),
                ("region_expression", "cursor() == cell(1598604)", "cursor() == cell(1598603)"),
                ("region_mark", "set(1598605, key)", "set(1598606, key)"),
                ("read_name", "getn(1598620,", "getn(1598621,"),
                ("statements", "put(1598620, slot,", "put(1598620, cell(7),"),
                ("region_arguments", "sub(cell(8), 1721016)", "sub(cell(8), 1721000)"),
                ("region_arguments", "offset < 512", "offset <= 512"),
                ("region_argument", "args == 0", "args != 0"),
                ("argument", "put(region_arguments(), n,", "put(region_arguments(), add(n, 1),"),
                ("effects_step", "put(region_arguments(), f(4),", "put(region_arguments(), f(5),"),
                ("region_effect", "add(p, 3) <= 1599980", "add(p, 3) < 1599980"),
                ("region_effect", "put(p, 2, n)", "put(p, 3, n)"),
                ("region_effect", "set(1598606, 2)", "set(1598607, 2)"),
                ("region_call", "set(1598607, 1599212)", "set(1598607, 1599215)"),
                ("region_call", "getn(cell(1598607), 1)", "getn(cell(1598607), 2)"),
                ("region_call", "add(first, mul(i, 3))", "add(first, mul(i, 2))"),
                ("region_call", "getn(q, 2)", "getn(q, 3)"),
                ("region_publish", "put(p, 2, key)", "put(p, 3, key)"),
                ("region_publish", "set(1598601, end)", "set(1598602, end)"),
                ("finish_body", "region_publish(ret)", "region_publish(name)"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            mutate(oil, "set(124, 0)", "set(117, 0)", "cell 117")
            mutate(oil, "set(124, 0)", "set(128, 0)", "packed text")
            mutate(oil, "set(124, 0)", "set(4194304, 0)", "outside workspace")
            mutate(oil, "let limit = 4194304;", "let limit = 4200000;", "model driver.*overlaps")
            mutate(oil, "else { 70000 })", "else { 70001 })", "overlaps template decoder")
            mutate(oil, "{ 12000 } else", "{ 12001 } else", "argument origins.*overlaps strict template")
            mutate(oil, "1718784) != 0 { 12000", "1718784) == 0 { 12000", "code: expected")
            mutate(oil, "1942000", "1941999", "argument origins.*overlaps strict template")
            mutate(oil, "1950800", "1950191", "loan pairs.*overlaps argument origins")
            mutate(oil, "1950800", "1950192", "loan pairs.*overlaps extended store state")
            mutate(oil, "1950800", "1950798", "loan pairs.*overlaps store and window arena")
            mutate(oil, "1950800", "1950849", "loan pairs.*outside scratch")
            mutate(oil, "1950200", "1950199", "store and window arena.*overlaps extended store state")
            mutate(oil, "1950799", "1950801", "loan pairs.*overlaps store and window arena")
            mutate(oil, "1718797", "1718796", "checked profile.*overlaps decoded literal length")
            mutate(oil, "1718797", "1718798", "nested view cursors.*overlaps checked profile")
            for fn, old, new in [
                ("driver_option", "inc(1718797)", "inc(1718798)"),
                ("driver_options", "set(1718800, 1)", "set(1718799, 1)"),
                ("header", "set(1718799, cell(1718798))", "set(1718799, cell(1718799))"),
                ("header", "set(1950193, 0)", "set(1950192, 0)"),
                ("header", "set(1950197, cell(1950196))", "set(1950197, cell(1950197))"),
                ("header", "set(1950198, 0)", "set(1950199, 0)"),
                ("store_slot", "1950193", "1950194"),
                ("remember_store", "stage_write(cell(row), dest, view)", "stage_write(cell(row), view, dest)"),
                ("remember_transfer", "stage_write(header, dest, aux)", "stage_write(header, aux, dest)"),
                ("stage_write", "cell(1950197)", "cell(1950196)"),
                ("stage_write", "flags >= 24", "flags > 24"),
                ("stage_write", "add(p, 3) > cell(1718799)", "add(p, 3) >= cell(1718799)"),
                ("stage_write", "add(p, 3) > cell(1718799)", "add(p, 2) > cell(1718799)"),
                ("stage_write", "cell(1950198) | 2", "cell(1950198) | 1"),
                ("stage_write", "put(p, 2, tail)", "put(p, 3, tail)"),
                ("stage_write", "set(1950197, add(p, 3))", "set(1950197, add(p, 2))"),
                ("store_window", "sub(cell(1718799), 2)", "sub(cell(1718799), 1)"),
                ("store_window", "p < cell(1950197)", "p <= cell(1950197)"),
                ("store_window", "p < cell(1950197)", "p < cell(1950196)"),
                ("store_window", "put(p, 1, limit)", "put(p, 2, limit)"),
                ("store_window", "mul(p, 4294967296)", "mul(p, 2147483648)"),
                ("window_span", "slice_parameter(view) != 0", "slice_parameter(view) == 0"),
                ("window_minimum", "getn(view / 4294967296, 1)", "getn(view / 4294967296, 2)"),
                ("alias_view", "window_minimum(view)", "window_minimum(span)"),
                ("finish_body", "pair_facts(1721025, 2147483648)", "pair_facts(1721025, 1073741824)"),
                ("finish_body", "6 | mul(cell(1950198) & 2, 128)", "6 | mul(cell(1950198) & 2, 64)"),
                ("finish_body", "save(10, cell(1950196))", "save(10, cell(1950197))"),
                ("finish_body", "set(1950196, f(11))", "set(1950196, f(10))"),
                ("finish_body", "set(1718798, cell(1718799))", "set(1718798, cell(1718798))"),
                ("helper_write", "set(1950199, 0)", "set(1950198, 0)"),
                ("helper_write", "tag == 6 && extended_write", "tag == 5 && extended_write"),
                ("extended_write", "sub(getn(row, 2), first) / 3", "sub(getn(row, 2), first) / 2"),
                ("extended_write", "add(first, mul(i, 3))", "add(first, mul(i, 4))"),
                ("extended_write", "getn(p, 2)", "getn(p, 3)"),
                ("extended_write", "cell(row) & 256", "cell(row) & 128"),
                ("uncertain_write", "set(1950199, 1)", "set(1950200, 1)"),
                ("unknown_loan", "getn(1719808, i)", "getn(1719809, i)"),
                ("begin_loan", "set(1718794, 33554433)", "set(1718794, 33554432)"),
                ("overlaps_loan", "span != 33554433", "span != 33554432"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            mutate(oil, "if n >= 16 ||", "if n > 16 ||", "argument: expected")
            mutate(oil, "put(argument_origins(), n,", "put(argument_origins(), add(n, 1),", "argument: expected")
            mutate(oil, "sub(d, fnbase(0)) / 7, 3", "sub(d, fnbase(0)) / 7, 4", "loan_pairs: expected")
            mutate(oil, "sub(i / 4, 1)", "sub(i / 4, 0)", "pair_row: expected")
            mutate(oil, "mul(i % 4, 16)", "mul(i % 4, 17)", "pair_scale: expected")
            for fn, old, new in [
                ("pair_facts", "range(15)", "range(16)"),
                ("pair_facts", "sub(15, k)", "sub(16, k)"),
                ("pair_facts", "add(base, pair_row(i))", "add(base, i)"),
                ("pair_facts", "mul(pair_scale(i), origin_bit(i))", "pair_scale(i)"),
                ("pair_facts", "cell(p) | mul(bits & mask, scale)", "mul(bits, scale)"),
                ("remember_pair", "cell(1721025) & 512", "cell(1721025) & 256"),
                ("remember_pair", "pair_facts(1721025, key", "pair_facts(1721026, key"),
                ("remember_pair", "mul(writers, 281474976710656)", "mul(writers, 4294967296)"),
                ("argument", "cell(row) & 767", "cell(row) & 512"),
                ("argument", "pair_argument(row, n, t)", "pair_argument(row, add(n, 1), t)"),
                ("pair_argument", "save(5, 0)", "save(8, 0)"),
                ("pair_argument", "save(8, pair_facts(row, 0))", "save(9, pair_facts(row, 0))"),
                ("pair_argument", "mul(root, 144115188075855872)", "mul(root, 288230376151711744)"),
                ("pair_origin", "origin_bit(sub(root, 1))", "origin_bit(root)"),
                ("pair_write", "getn(pairs, pair_row(hi))", "getn(pairs, pair_row(lo))"),
                ("pair_write", "let view = getn(args, j)", "let view = getn(args, i)"),
                ("conflicting_parameters", "pair_origin(getn(args, j), packed, j)", "getn(args, j)"),
                ("helper_write", "(cell(row) & 512) != 0", "(cell(row) & 256) != 0"),
                ("fixed_write", "remember_pair(cell(1718786), roots, dest)", "remember_pair(cell(1718786), f(5), dest)"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            mutate(oil, "let earlier = (if (a & bit) != 0 { b } else { a }) & sub(bit, 1)",
                   "let earlier = a | b", "loan_conflict: expected")
            mutate(oil, "set(6, prefix)", "set(6, add(prefix, 1))", "order_functions: expected")
            mutate(oil, "put(root, 13, 0)", "put(root, 14, 0)", "header: expected")
            mutate(oil, "set(argument_origins(), 0)", "put(argument_origins(), 1, 0)", "header: expected")
            mutate(oil, "put_cell(root, 40)", "put_cell(root, 6)", "header: expected")
            mutate(oil, "if s == 40 { finish_body()", "if s == 6 { finish_body()", "compile_body: expected")
            mutate(oil, "(f(9) | f(10) | f(11)) == 0", "(f(9) | f(10)) == 0", "finish_body: expected")
            mutate(oil, "f(13) != 255", "f(13) != 254", "finish_body: expected")
            mutate(oil, "save(11, f(15))", "save(11, f(16))", "finish_body: expected")
            mutate(oil, "== 0 && cell(argument_origins()) != 0", "!= 0 && cell(argument_origins()) != 0",
                   "finish_body: expected")
            mutate(oil, "range(3) { save(add(9, i)", "range(4) { save(add(9, i)", "finish_body: expected")
            mutate(oil, "getn(argument_origins(), i)", "getn(argument_origins(), add(i, 1))", "finish_body: expected")
            mutate(oil, "(cell(pairs) & 255)", "(cell(pairs) & 1)", "conflicting_parameters: expected")
            for fn in ("straight_store", "capture_path"):
                mutate(oil, "cell(1721039) == 0", "cell(1721038) == 0", f"{fn}: expected", fn=fn)
                mutate(oil, "add(1721048, mul(i, 16))", "add(1721048, mul(i, 17))", f"{fn}: expected", fn=fn)
            mutate(oil, "state == 50 || state == 51", "state == 50", "straight_store: expected")
            mutate(oil, "getn(prev, add(3, i))", "getn(prev, add(4, i))", "plan: expected")
            for old, new in [
                ("put(base, 4, input)", "put(base, 5, input)"),
                ("set(argument_origins(), getn(ty, 4))", "set(argument_origins(), getn(ty, 3))"),
                ("put(argument_origins(), f(4),", "put(argument_origins(), f(5),"),
                ("save(5, services % 10)", "save(4, services % 10)"),
                ("let d = getn(base, 3)", "let d = getn(base, 5)"),
            ]:
                mutate(oil, old, new, "effects_step: expected")
            for fn, old, new in [
                ("header", "put(argument_origins(), 3, 0)", "put(argument_origins(), 2, 0)"),
                ("store_slot", "cell(1721029) == 255", "cell(1721030) == 255"),
                ("store_slot", "1942003", "1942004"),
                ("remember_store", "let row = store_slot()", "let row = 1721029"),
                ("remember_store", "put(row, 1, dest)", "put(row, 2, dest)"),
                ("remember_store", "put(row, 2, view)", "put(row, 3, view)"),
                ("double_store", "tag <= 68", "tag <= 69"),
                ("store_header", "4294967295, 8192", "4294967295, 4096"),
                ("store_header", "549755813888", "1099511627776"),
                ("store_view", "67108863", "33554431"),
                ("store_view", "549755813888", "1099511627776"),
                ("store_lane", "33554432", "16777216"),
                ("lane_address", "33554431", "16777215"),
                ("finish_body", "let next = add(argument_origins(), 3)", "let next = add(argument_origins(), 4)"),
                ("finish_body", "store_header(f(13) | 64", "store_header(f(13) | 128"),
                ("finish_body", "store_lane(getn(next, 1))", "store_lane(getn(next, 2))"),
                ("finish_body", "store_header(cell(next), getn(next, 2))", "store_header(cell(next), getn(next, 3))"),
                ("fixed_write", "(header / 256) & 31", "(header / 256) & 63"),
                ("fixed_write", "getn(args, sub(operand, 1))", "getn(args, operand)"),
                ("fixed_write", "getn(args, sub(saved / 4294967296, 1))", "getn(args, saved / 4294967296)"),
                ("argument", "store_view(cell(row)) == ref", "store_view(getn(row, 2)) == ref"),
                ("argument", "save(5, cell(1718785))", "save(8, cell(1718785))"),
                ("argument", "cell(store_slot()) == 0", "cell(1721029) == 0"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            mutate(oil, "kind | mul(value / 4294967296, 256)", "kind | mul(value / 4294967296, 128)",
                   "remember_store: expected")
            mutate(oil, 'is_at(name, "packed_copy") { 5 }', 'is_at(name, "packed_copy") { 4 }', "store_kind: expected")
            for old, new in [
                ("set(1942000, header)", "set(1941999, header)"),
                ("set(1942000, header)", "set(1942016, header)"),
                ("set(1942000, header)", "set(argument_origins(), header)"),
                ("cell(1721029) == 0 && cell(1942000) == 0", "cell(1942000) == 0"),
                ("&& cell(1942000) == 0", ""),
                ("count == unknown", "count != unknown"),
                ("kind | mul(n, 256)", "kind | mul(n, 128)"),
                ("set(1942001, dest)", "set(1942002, dest)"),
                ("set(1942002, aux)", "set(1942003, aux)"),
            ]:
                mutate(oil, old, new, "remember_transfer: expected", fn="remember_transfer")
            for fn, old, new in [
                ("transfer_write", "sat_sub(limit, a)", "sat_sub(limit, lo)"),
                ("transfer_write", "width == 0 || least > width", "least > width"),
                ("transfer_write", "kind, dest, aux, count, conditional", "kind, aux, dest, count, conditional"),
                ("transfer_write", "mul(sub(add(lo, least), hi), scale)", "scale"),
                ("transfer_fits", "span_fits(b, n, 33554432)", "span_fits(hi, n, 33554432)"),
                ("helper_transfer", "transfer_address(args, tail)", "transfer_address(args, address)"),
                ("helper_transfer", "9223372036854775807) / 256", "9223372036854775807) / 128"),
                ("deferred_operand", "tag <= 10", "tag <= 9"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            mutate(oil, "variable(cell(1721021) & 255)", "variable(cell(1721021))", "store_operand: expected")
            for fn, old, new in [
                ("bind", "put(q, 6, 0)", "put(q, 7, 0)"),
                ("statements", "save(14, cursor())", "save(15, cursor())"),
                ("statements", "save(6, f(14))", "save(6, f(13))"),
                ("statements", "put(variable(slot), 6, operand)", "put(variable(slot), 5, operand)"),
                ("alias_operand", "v >= variable(cell(7))", "v > variable(cell(7))"),
                ("alias_operand", "cell(8) >= 1721048", "cell(8) > 1721048"),
                ("alias_operand", "let ref = getn(v, 6)", "let ref = getn(v, 7)"),
                ("alias_operand", "sub(33554432, ref & 4294967295)", "33554432"),
                ("store_operand", "alias_operand(v, t, first, value)", "value"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            mutate(oil, "mul(add(sub(v, variable(0)) / 7, 1),", "mul(add(sub(v, variable(0)) / 7, 2),",
                   "store_operand: expected")
            mutate(oil, "let base = getn(args, sub(param, 1))", "let base = getn(args, param)",
                   "store_address: expected", fn="store_address")
            mutate(oil, "let view = getn(args, j)", "let view = getn(args, add(j, 1))", "store_overlap: expected",
                   fn="store_overlap")
            for fn in ("store_overlap", "narrow_span"):
                mutate(oil, "count != 0 && span_fits(start, count", "span_fits(start, count", f"{fn}: expected", fn=fn)
            mutate(oil, "&& helper_write(d)", "&& helper_write(f(14))", "invoke_known: expected")
            for old, new in [
                ("set(slot, 255)", "set(1721030, 255)"),
                ("d < cell(1718788)", "d <= cell(1718788)"),
                ("(cell(row) & 255) == 0", "(cell(row) & 255) != 0"),
                ("if kind == 5 { 1 } else { 2 }", "if kind == 5 { 2 } else { 3 }"),
                ("if kind == 5 { 2 } else { 1 }", "if kind == 5 { 1 } else { 2 }"),
                ("let address = getn(row, 1)", "let address = getn(row, 2)"),
                ("let tail = getn(row, 2)", "let tail = getn(row, 3)"),
                ("lane_address(address & 4294967295)", "lane_address(address / 4294967296)"),
                ("lane_address(address / 4294967296)", "lane_address(address & 4294967295)"),
                ("store_view(header), f(8)", "store_view(header), f(5)"),
                ("store_view(tail), f(5)", "store_view(tail), f(8)"),
                ("first == 0 &&", "first != 1 &&"),
                ("helper_transfer(d, args, header, address, tail)", "helper_transfer(d, args, header, tail, address)"),
            ]:
                mutate(oil, old, new, "helper_write: expected", fn="helper_write")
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
            mutate(oil, "1718794", "1718793", "current loan fact.*overlaps last local read frame")
            mutate(oil, "1718795", "1718794", "live loan count.*overlaps current loan fact")
            mutate(oil, "1718796", "1718800", "decoded literal length.*overlaps must-use state")
            mutate(oil, "1719744", "1719743", "local facts.*overlaps false exclusions")
            mutate(oil, "1719808", "1719807", "loan spans.*overlaps local facts")
            mutate(oil, "1719808", "1719937", "locals.*overlaps loan spans")
            mutate(oil, "put(1719744, index, 0)", "put(1719744, slot, 0)", "bind: expected")
            mutate(oil, "sub(v, variable(0)) / 7", "sub(v, variable(0)) / 6", "read_name: expected")
            mutate(oil, "put(1719744, slot,", "put(1719744, add(slot, 1),", "statements: expected")
            mutate(oil, "put(1719808, cell(1718795),", "put(1719808, slot,", "push_loan: expected")
            mutate(oil, "inc(1718795)", "inc(1718795); inc(1718795)", "push_loan: expected")
            for fn, old, new in [
                ("collection_limit", "require(end <= 64,", "require(end <= 65,"),
                ("collection_item", "reserve_slots(type_width(ty))", "reserve_slots(1)"),
                ("loop_start", "f(8) == 9", "f(8) == 6"),
                ("loop_start", "begin_loan()", "push_loan()"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            mutate(oil, "range(cell(1718795))", "range(add(cell(1718795), 1))", "overlaps_loan: expected")
            mutate(oil, "set(1718795, 0)", "set(1718795, 1)", "header: expected")
            mutate(oil, "save(13, cell(1718795))", "save(12, cell(1718795))", "block: expected")
            mutate(oil, "set(1718795, f(13))", "set(1718795, f(12))", "end_block: expected")
            mutate(oil, "put_cell(wrap_add(cell(8), k), x)", "put_cell(wrap_add(cell(8), 16), x)", "save: expected")
            mutate(oil, "set(argument_origins(), cell(1718794))", "put(argument_origins(), 16, cell(1718794))",
                   "save_bounds: expected")
            mutate(oil, "!= cell(argument_origins())", "!= cell(arm_path())", "merge_bounds: expected")
            mutate(oil, "t == 1 || t == 2 || t == 3 || t == 16", "t == 2 || t == 3 || t == 16",
                   "loan_product: expected", fn="loan_product")
            mutate(oil, "let fact = put_cell(1718794, 0)", "let fact = put_cell(1718795, 0)",
                   "integer_literal: expected")
            mutate(oil, "cell(17) <= 33554432 { add(cell(17), 1)", "cell(17) < 33554432 { add(cell(17), 1)",
                   "position_fact: expected")
            mutate(oil, "else { 33554434 }", "else { 33554433 }", "position_fact: expected")
            mutate(oil, "sub(position_fact(), 1)", "position_fact()", "span_operand: expected")
            mutate(oil, "set(argument_origins(), if cell(9) == 1", "put(argument_origins(), 16, if cell(9) == 1",
                   "save_bounds: expected")
            mutate(oil, "let fact = if cell(9) == 1 { position_fact()", "let fact = if cell(9) == 1 { cell(17)",
                   "merge_bounds: expected")
            mutate(oil, "joined_span(cell(argument_origins()), fact)", "joined_span(cell(call_loans()), fact)",
                   "merge_bounds: expected")
            mutate(oil, "choice == 1 || prior == current", "choice == 1", "joined_span: expected")
            mutate(oil, "f(14) < fnbase(cell(29)) {", "f(14) <= fnbase(cell(29)) {", "argument: expected")
            mutate(oil, "cell(loan_pairs(f(14)))", "cell(loan_pairs(f(15)))", "argument: expected")
            mutate(oil, "n, store_operand(t)", "add(n, 1), store_operand(t)", "argument: expected")
            mutate(oil, "n, span_operand(t)", "add(n, 1), span_operand(t)", "argument: expected")
            mutate(oil, "narrow_span(a, b, getn(args, 2))", "narrow_span(a, b, getn(args, 16))", "slice_span: expected")
            mutate(oil, "let c = getn(args, 2)", "let c = getn(args, 16)", "overlapping_write: expected")
            for fn, old, new in [
                ("loan_product", "t == 3 || t == 16", "t == 16"),
                ("simple", "add(cell(1718796), 1)", "cell(1718796)"),
                ("simple", "cell(1718796)", "cell(1718797)"),
                ("span_operand", "wrap_sub(cell(1718794), 1)", "wrap_add(cell(1718794), 1)"),
                ("header", "set(1942006, 0)", "set(1942007, 0)"),
                ("header", "forget_bytes()", "set(1942006, 0)"),
                ("forget_bytes", "range(7)", "range(8)"),
                ("forget_bytes", "put(1942006, i", "put(1942005, i"),
                ("loops", "cell(8) == 1721048", "cell(8) == 1721064"),
                ("loops", "set(1942006, cell(18))", "set(1942007, cell(18))"),
                ("loops", "(f(10) | f(11)) != 0", "f(10) != 0"),
                ("read_name", "variable(cell(1721051))", "variable(cell(1721052))"),
                ("infix", "save(9, fill_term())", "save(8, fill_term())"),
                ("apply_operator", "set(1942007, term)", "set(1942008, term)"),
                ("fill_term", "cell(1942007) != 0", "cell(1942006) != 0"),
                ("fill_binary", "right <= 257", "right <= 258"),
                ("fill_add", "281474976710656, n) <= 255", "281474976710656, n) <= 256"),
                ("fill_fits", "filled_byte(term, sub(n, 1))", "filled_byte(term, 0)"),
                ("fill_fits", "sub(scale, 1)) <= 256", "sub(scale, 1)) <= 257"),
                ("filled_byte", "term / 4294967296) & 65535", "term / 4294967296) & 255"),
                ("argument", "put(argument_origins(), 2, fill_term())", "put(argument_origins(), 1, fill_term())"),
                ("remember_byte", "getn(argument_origins(), 2)", "getn(argument_origins(), 1)"),
                ("remember_byte", "cell(8) == 1721080", "cell(8) == 1721096"),
                ("remember_byte", "cell(1721064) == 11", "cell(1721065) == 11"),
                ("remember_byte", "fill_fits(term, n)", "term != 0"),
                ("remember_byte", "set(1942008, mul", "set(1942007, mul"),
                ("remember_byte", "set(1942009, term)", "set(1942010, term)"),
                ("remember_byte", "set(1942012, cell(1942011))", "set(1942013, cell(1942011))"),
                ("remember_byte", "set(1942010, mul", "set(1942009, mul"),
                ("known_byte", "cell(1942009)", "cell(1942008)"),
                ("known_byte", "range(3)", "range(4)"),
                ("known_byte", "getn(1942010, j)", "getn(1942011, j)"),
                ("workspace_writer", "(getn(d, 5) & 8192)", "(getn(d, 5) & 16384)"),
                ("workspace_value", "cell(125) | 8192", "cell(125) | 16384"),
                ("workspace_value", "fill_add(getn(argument_origins(), 2)", "fill_add(getn(argument_origins(), 3)"),
                ("effects_step", "cell(125) | 8192", "cell(125) | 16384"),
                ("emit_known", "set(1942007, value)", "set(1942006, value)"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            for fn in ("unbounded_type", "merge_bounds", "integer_literal"):
                mutate(oil, "set(1942007, 0)", "set(1942008, 0)", f"{fn}: expected", fn=fn)
            mutate(oil, "set(1718796, sub(", "set(1718797, sub(", "simple: expected")
            mutate(oil, "549536", "549535", "field loan pairs.*overlaps field bounds")
            mutate(oil, "549536", "549874", "tokens.*overlaps field loan pairs")
            mutate(oil, "549536, mul(slot, 2)", "549536, mul(slot, 1)", "bind_fields: expected")
            mutate(oil, "type_width(t)) > 64", "type_width(t)) > 65", "local origin mask")
            mutate(oil, "reserve_slots(sub(type_width(t), 1))", "reserve_slots(sub(type_width(t), 2))",
                   "reserve_fields: expected")
            if Compiler(root).deferred_arrays:
                mutate(oil, "array_parameter(ty) { 16 }", "array_parameter(ty) { 1 }", "prefix: expected", fn="prefix")
                mutate(oil, "sub(f(15), 46) % 4", "sub(f(15), 46) % 5", "fixed_element: expected", fn="fixed_element")
                mutate(oil, "pop_fields(field_words(ty))", "pop_fields(n)", "fixed_element: expected", fn="fixed_element")
                mutate(oil, "field_words(field) != field_words(actual)", "field_words(field) != value_width(actual)",
                       "constructor_argument: expected", fn="constructor_argument")
            else:
                mutate(oil, "pop_fields(value_width(ty))", "pop_fields(n)", "fixed_element: expected", fn="fixed_element")
                mutate(oil, "field_words(field) != value_width(cell(9))", "field_words(field) != 2",
                       "constructor_argument: expected", fn="constructor_argument")
            for fn, old, new in [
                ("is_option_array", "t <= 40", "t <= 42"),
                ("is_array_value", "is_option_array(t)", "is_option(t)"),
                ("fixed_type", "mul(sub(item, 17), 4)", "mul(sub(item, 17), 3)"),
                ("fixed_item", "sub(t, 29) / 4", "sub(t, 29) / 3"),
                ("fixed_length", "sub(t, 29) % 4", "sub(t, 29) % 5"),
                ("fixed_annotation", "n <= 4", "n <= 5"),
                ("value_width", "mul(2, fixed_length(t))", "fixed_length(t)"),
                ("fixed_element", "must(n < 4", "must(n <= 4"),
                ("array_register", "value_width(fixed_item(cell(9)))", "1"),
                ("fixed_operation", "n <= 7", "n <= 8"),
                ("fixed_operation", "save(5, ty)", "save(4, ty)"),
                ("fixed_operation", "src >= end", "src > end"),
                ("fixed_operation", "i >= end", "i > end"),
                ("checked_element", "discard(value_width(ty))", "discard(n)"),
                ("checked_element", "pop_updated(value_width(ty))", "pop_updated(n)"),
                ("payload_annotation", "value_width(t) <= 7", "value_width(t) <= 8"),
                ("payload_annotation", "value_width(t) <= 15", "value_width(t) <= 16"),
                ("array_parameter", "t <= 61", "t <= 62"),
                ("field_parameter", "sub(t, 46) / 4", "sub(t, 46) / 3"),
                ("fixed_annotation", "mul(sub(item, 10), 4)", "mul(sub(item, 10), 5)"),
                ("field_words", "sub(t, 46) % 4", "sub(t, 46) % 5"),
                ("specialize_field", "sub(field, 46) % 4", "sub(field, 46) % 3"),
                ("record_declaration", "mul(16, field_words(t))", "mul(16, 1)"),
                ("record_declaration", "packed <= 256", "packed <= 272"),
                ("record_declaration", "count <= 8", "count <= 9"),
                ("field_register", "sub(last, j)", "sub(last, i)"),
                ("constructor_argument", "push_fields(field_words(field))", "push_fields(2)"),
                ("labeled_fields", "add(add(dest, 1), j)", "add(dest, j)"),
                ("project_field", "move_field(add(src, j), j)", "move_field(add(src, j), 0)"),
                ("result_pair", "mul(error ^ record_base(error), 65536)", "mul(error ^ record_base(error), 32768)"),
                ("payload_type", "(t / 512) & 511", "t / 512"),
                ("payload_type", "args & 65535", "args & 4095"),
                ("type_width", "add(1, if a > b", "add(1, if a < b"),
                ("shift_payload", "move_field(sub(dest, 1), dest)", "move_field(dest, sub(dest, 1))"),
                ("arm_field", "r < 9", "r <= 9"),
                ("stack_field", "arm_field(r)", "r"),
                ("stack_field", "mul(sub(r, 9), 8)", "mul(sub(r, 8), 8)"),
                ("move_field", "arm_field(dest)", "dest"),
                ("move_field", "mul(sub(dest, 9), 8)", "mul(sub(dest, 8), 8)"),
                ("update_frame_copy", "word(4162785257)", "stack_field(9, true)"),
                ("header", "add(128, count)", "add(128, n)"),
                ("header", "words <= add(16, cell(99))", "words <= add(17, cell(99))"),
                ("header", "reserve_slots(sub(words, n))", "reserve_slots(n)"),
                ("indexed_argument", "push_fields(type_width(t))", "push_fields(value_width(t))"),
                ("push_fields", "sub(sub(n, 1), i)", "sub(n, i)"),
                ("pop_fields", "stack_field(add(i, 1), false)", "stack_field(i, false)"),
                ("load_product", "local(add(slot, sub(sub(n, 1), i))", "local(add(slot, sub(n, i))"),
                ("store_product", "range(type_width(d))", "range(value_width(d))"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            mutate(oil, "mul(scale, origin_bit(i)", "mul(scale, origin_bit(slot)", "bind_fields: expected")
            mutate(oil, "add(dest, mul(i, 2))", "add(dest, mul(i, 3))", "bind_fields: expected")
            mutate(oil, "put(p, 1, if join", "put(p, 2, if join", "copy_field_loans: expected")
            mutate(oil, "getn(row, mul(i, 2))", "getn(row, i)", "field_origins: expected")
            mutate(oil, "getn(row, mul(j, 2))", "getn(row, mul(j, 3))", "field_fact: expected")
            mutate(oil, "range(i) with bits = prior", "range(8) with bits = prior", "field_fact: expected")
            mutate(oil, "aliases & (255 ^ replaced)", "aliases", "field_fact: expected")
            mutate(oil, "fact & 144115188075855871", "fact & 288230376151711743", "field_span: expected")
            mutate(oil, "getn(row, add(mul(i, 2), 1))", "getn(row, add(mul(i, 2), 2))", "field_value: expected")
            mutate(oil, "field_span(field_value(i))", "field_value(i)", "project_field: expected")
            mutate(oil, "let position = field_value(i)", "let position = field_value(add(i, 1))",
                   "copy_field_loans: expected")
            mutate(oil, "joined_span(getn(p, 1), position)", "joined_span(cell(p), position)", "copy_field_loans: expected")
            mutate(oil, "put(dest, 1, if cell(9) == 1", "put(dest, 2, if cell(9) == 1", "constructor_argument: expected")
            mutate(oil, "put(p, 1, field_span(fact))", "put(p, 2, field_span(fact))", "bind_fields: expected")
            mutate(oil, "loan_product(t) { put(1719744, index", "loan_product(t) { put(1719744, slot",
                   "bind: expected")
            mutate(oil, "loan_product(ty) {", "loan_product(t) {", "read_name: expected")
            mutate(oil, "put(1719744, slot, dest)", "put(1719744, slot, cell(1718794))", "bind_fields: expected")
            mutate(oil, "bind_fields(slot)", "bind_fields(cell(7))", "statements: expected")
            mutate(oil, "slot, payload_loan(fact, ty)", "add(slot, 1), payload_loan(fact, ty)", "match_arm: expected")
            mutate(oil, "&& (ty == 6 || is_enum(ty) || is_option(ty))", "", "match_arm: expected")
            mutate(oil, "is_enum(payload) || is_option(payload)", "is_enum(payload)", "tagged_loan: expected")
            mutate(oil, "cell(9) == 9) && cell(1718794)", "cell(9) == 9) && f(6) == 0 && cell(1718794)",
                   "statements: expected")
            mutate(oil, "288230376151711743", "288230376151711744", "tagged_loan: expected")
            mutate(oil, "loan_tag(fact) / 4", "loan_tag(fact) / 2", "payload_loan: expected")
            mutate(oil, "put(loans, 2, 0)", "put(loans, 3, 0)", "begin_call: expected")
            mutate(oil, "set(1927200, 0)", "set(1927201, 0)", "header: expected")
            for fn, old, new in [
                ("apply_operator", "cell(1927200) >= 3", "cell(1927201) >= 3"),
                ("argument", "save(8, cell(1718794))", "save(5, cell(1718794))"),
                ("argument", "cell(1718794) <= 33554433", "cell(1718794) <= 33554434"),
                ("straight_capture", "capture_path() == 1", "capture_path() != 0"),
                ("capture_path", "s == 51 || s == 52", "s == 51"),
                ("capture_path", "getn(p, 9) != getn(p, 4)", "getn(p, 9) == getn(p, 4)"),
                ("conditional", "put(call_loans(), 1, cell(1927200))", "put(call_loans(), 2, cell(1927200))"),
                ("conditional", "put(call_loans(), 2, cell(1927200))", "put(call_loans(), 3, cell(1927200))"),
                ("conditional", "join_capture(getn(call_loans(), 2)", "join_capture(getn(call_loans(), 1)"),
                ("join_capture", "let choice = cell(call_loans())", "let choice = getn(call_loans(), 1)"),
                ("loop_start", "put(call_loans(), 1,", "put(call_loans(), 3,"),
                ("repeat_capture", "getn(call_loans(), 1)", "getn(call_loans(), 2)"),
                ("repeat_capture", "transfer_high(cell(1927202))", "transfer_high(cell(1927201))"),
                ("repeat_capture", "getn(call_loans(), 2)", "getn(call_loans(), 3)"),
                ("repeat_output", "let hi = f(9)", "let hi = f(10)"),
                ("header", "set(1718812, 0)", "set(1718811, 0)"),
                ("header", "set(1942015,", "set(1942016,"),
                ("incoming_capture", "cell(1942015) >= 3", "cell(1942015) > 3"),
                ("effects_step", "unknown_capture(true)", "unknown_capture(false)"),
                ("unknown_capture", "cell(1927200) != 2", "cell(1927200) != 1"),
                ("unknown_capture", "set(1942015, 20971523)", "set(1942014, 20971523)"),
                ("capture_output", "inc(p)", "inc(1927200)"),
                ("known_output", "cell(loan_pairs(d)) == 130", "cell(loan_pairs(d)) == 129"),
                ("capture_count", "sub(position_fact(), 1)", "position_fact()"),
                ("append_prefix", "getn(loan_pairs(d), 1)", "getn(loan_pairs(d), 2)"),
                ("append_output", "append_prefix(1942015,", "append_prefix(1942016,"),
                ("append_output", "append_prefix(1927200,", "append_prefix(1927203,"),
                ("stage_capture", "cell(1718812) == 0", "cell(1718812) != 0"),
                ("stage_capture", "set(1718812, header)", "set(1718813, header)"),
                ("stage_capture", "set(1942013, dest)", "set(1942012, dest)"),
                ("stage_capture", "set(1942014, cap)", "set(1942015, cap)"),
                ("stage_capture", "mul(state, 256)", "mul(state, 128)"),
                ("stage_capture", "mul(cell(1942015), 17179869184)", "mul(cell(1942015), 8589934592)"),
                ("stage_capture", "mul(mode, 1152921504606846976)", "mul(mode, 576460752303423488)"),
                ("stage_capture", "stage_write(header, dest, cap)", "stage_write(header, cap, dest)"),
                ("committed_overlap", "overlaps_cells(start, size)", "overlaps_cells(cap, size)"),
                ("committed_overlap", "mul(start, 8)", "start"),
                ("committed_overlap", "start >= 4194304", "start > 4194304"),
                ("committed_overlap", "sub(state & 8388607, 3)", "sub(state & 8388607, 2)"),
                ("capture_overlap", "skipped_position()", "false"),
                ("capture_summary", "(header & 767) == 518", "(header & 767) == 6"),
                ("replay_capture", "(header / 17179869184) & 67108863", "header / 17179869184"),
                ("replay_capture", "(header / 256) & 67108863", "header / 256"),
                ("replay_capture", "header / 1152921504606846976", "header / 576460752303423488"),
                ("replay_capture", "transfer_address(args, cap)", "transfer_address(args, dest)"),
                ("replay_capture", "set(1927201, start)", "set(1927202, start)"),
                ("replay_capture", "set(1927202, size)", "set(1927203, size)"),
                ("commit_capture", "set(1942015,", "set(1942016,"),
                ("commit_capture", "let state = cell(1927200)", "let state = cell(1927199)"),
                ("commit_capture", "!conditional && straight_capture()", "straight_capture()"),
                ("commit_capture", "set(1927200, 0)", "set(1927201, 0)"),
                ("helper_write", "(cell(row) & 255) >= 128", "(cell(row) & 255) > 128"),
                ("helper_write", "tag == 10", "tag == 9"),
                ("finish_body", "stage_capture(1)", "stage_capture(0)"),
                ("finish_body", "save(9, 130)", "save(9, 131)"),
                ("finish_body", "save(9, cell(1718812))", "save(9, cell(1718811))"),
                ("finish_body", "save(10, cell(1942013))", "save(10, cell(1942012))"),
                ("finish_body", "save(11, cell(1942014))", "save(11, cell(1942015))"),
                ("finish_body", "save(10, cell(1942015))", "save(10, cell(1942014))"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            for old, new in [
                ("let state = cell(1927200)", "let state = cell(1927199)"),
                ("(getn(d, 5) & 16384)", "(getn(d, 5) & 32768)"),
                ("set(1927200, 3)", "set(1927200, 2)"),
                ("set(1927201, dest)", "set(1927200, dest)"),
                ("set(1927202, cap)", "set(1927203, cap)"),
                ("let cap = getn(argument_origins(), 1)", "let cap = getn(argument_origins(), 2)"),
            ]:
                mutate(oil, old, new, "capture_overlap: expected", fn="capture_overlap")
            mutate(oil, "getn(d, 5) & 57344", "getn(d, 5) & 49152", "note_dependency: expected")
            mutate(oil, "cell(125) | 16384", "16384", "note_dependency: expected")
            mutate(oil, "slots | cell(125)", "slots", "finish_body: expected")
            mutate(oil, "(slots / 256) & 31", "(slots / 256) & 63", "emit_known: expected")
            mutate(oil, "(getn(d, 5) / 256) & 31", "(getn(d, 5) / 256) & 63", "plan: expected")
            mutate(oil, "if n < cell(wrap_add(record_type, 1))", "if n <= cell(wrap_add(record_type, 1))",
                   "argument_expr: expected")
            mutate(oil, "f(10) & 7", "f(10) & 15", "constructor_argument: expected")
            mutate(oil, "add(argument_origins(), mul(i, 2))", "add(argument_origins(), mul(i, 3))",
                   "constructor_argument: expected")
            mutate(oil, "put(dest, 1, if cell(9)", "put(dest, 2, if cell(9)", "constructor_argument: expected")
            mutate(oil, "copy_field_loans(argument_origins(), f(9)", "copy_field_loans(call_loans(), f(9)",
                   "record_update: expected")
            for join, fn in [("false", "save_bounds"), ("true", "merge_bounds")]:
                mutate(oil, f"copy_field_loans(argument_origins(), 0, {join})",
                       f"copy_field_loans(arm_path(), 0, {join})", f"{fn}: expected")
            for fn, old, new in [
                ("match_step", "put(call_loans(), 1,", "put(call_loans(), 3,"),
                ("variant_match", "put(call_loans(), 1,", "put(call_loans(), 3,"),
                ("variant_match", "put(call_loans(), 2,", "put(call_loans(), 1,"),
                ("variant_arm", "add(call_loans(), 2)", "add(call_loans(), 3)"),
                ("variant_arm", "slot, cell(subject)", "add(slot, 1), cell(subject)"),
                ("variant_arm", "put(guard, 9,", "put(guard, 8,"),
                ("conditional", "set(f(9), 0)", "set(f(8), 0)"),
                ("infix", "save(9, cell(1718794))", "save(9, cell(1718795))"),
                ("position_test", "sub(f(9), 1)", "sub(f(8), 1)"),
                ("skipped_position", "range(depth)", "range(add(depth, 1))"),
                ("skipped_position", "sub(loans, mul(add(i, 1), 3))", "sub(loans, mul(add(i, 1), 4))"),
                ("slice_parameter", "(span / 67108864) & 31", "(span / 67108864) & 15"),
                ("header", "put(1719744, i,", "put(1719744, add(i, 1),"),
                ("begin_loan", "slice_parameter(cell(1718794)) != 0", "slice_parameter(cell(1718794)) == 0"),
                ("narrow_span", "parent & 67108863", "parent & 33554431"),
                ("finish_body", "save(9, 128)", "save(9, 129)"),
                ("finish_body", "save(10, fact)", "save(12, fact)"),
                ("wrapped_loan", "cell(row) != 128", "cell(row) != 129"),
                ("wrapped_loan", "let fact = getn(row, 1)", "let fact = getn(row, 3)"),
                ("wrapped_loan", "getn(argument_origins(), sub(param, 1))", "getn(argument_origins(), param)"),
                ("wrapped_loan", "(fact ^ span) | view", "fact | view"),
            ]:
                mutate(oil, old, new, f"{fn}: expected", fn=fn)
            mutate(oil, "1970000", "1967383", "callback bits.*overlaps callback masks")
            mutate(oil, "getn(1970000, t / 64)", "getn(1970001, t / 64)", "call_dependency")
            mutate(oil, "parent >= 1729192", "parent >= 1729208", "alias expressions.*overlaps parser frames")
            mutate(oil, "1928736", "1928735", "arm paths.*overlaps call loans")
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
            mutate(stream, "clear_slots(1719616, 128)", "clear_slots(1719616, 129)", "clear_request")
            mutate(stream, "clear_slots(548512, 1024)", "clear_slots(548512, 1025)", "clear_request")
            mutate(stream, "clear_slots(1718784, 4)", "clear_slots(1718784, 5)", "clear_request")
            mutate(stream, "clear_slots(1718790, 4)", "clear_slots(1718790, 2)", "clear_request")
            mutate(stream, "clear_slots(1718790, 4)", "clear_slots(1718790, 5)", "clear_request")
            mutate(stream, "set(117, 1)", "set(117, 1); set(1718784, 1)", "review strict scratch reuse")
            session = "tools/olsp/listener.oil"
            mutate("tools/ocheck/single.oil", "--checked", "--must-use", "review strict session option")
            mutate(stream, "label != option", "label == option", "main: expected")
            mutate(stream, "if strict {", "if !strict {", "start_session: expected", fn="start_session")
            mutate(stream, "set(NONSCALAR, 1)", "set(NONSCALAR, 0)", "start_session: expected")
            mutate(reuse, "cell(NONSCALAR) != 0", "cell(NONSCALAR) == 0", "compile_body: expected")
            mutate(stream, "request(strict)", "request(false)", "main: expected")
            mutate(stream, "check_frame(size, strict)", "check_frame(size, false)", "request: expected")
            mutate(stream, "check_frame(sub(pending, 1), strict)",
                   "check_frame(sub(pending, 1), false)", "main: expected")
            mutate(stream, "if !strict { remember_program() }", "remember_program()", "check_frame: expected")
            mutate(stream, "if strict { restart_check() }", "if strict { clear_request() }", "check_frame: expected")
            start = "start_session(option, strict)"
            for adapter in (stream, session):
                mutate(adapter, start, "start_session(option, false)", "main: expected")
            mutate(session, "--strict-borrows", "--must-use", "review strict session option")
            mutate(session, "--checked", "--must-use", "review strict session option")
            mutate(session, "check_frame(n, strict)", "check_frame(n, false)", "check_one: expected")
            mutate(session, "check_one(peer, size, strict)", "check_one(peer, size, false)", "main: expected")
            mutate(session, "check_one(peer, sub(pending, 1), strict)",
                   "check_one(peer, sub(pending, 1), false)", "main: expected")
            mutate(session, "let pending = cell(RETRY)", "let pending = 0", "main: expected")
            mutate(session, "finish_capture(peer, pending != 0)", "finish_capture(peer, false)", "main: expected")
            mutate(session, "if pending == 0 { 16384 }", "if pending == 0 { 16383 }", "main: expected")
            for write in ("inc(1718784)", "set(1718788, 1)", "set(1718797, 1)"):
                mutate(session, start, f"{write}; {start}", "review strict scratch reuse")
            mutate(stream, "set(117, 1)", "set(117, 1); set(1950196, 0)", "review strict scratch reuse")
            mutate(stream, "if cell(117) == 1", "if cell(117) == 2", "diagnostic_end: expected")
            mutate(stream, "if cell(RETRY) != 0", "if cell(RETRY) == 0", "diagnostic: expected")
            mutate(session, "if retry {", "if !retry {", "finish_capture: expected")
            mutate(reuse, "header();", "set(8, BODY_ROOT);", "reuse_body: expected")
            mutate(reuse, "REPORT: u64 = 4130400", "REPORT: u64 = 4130327", "response.*overlaps")
            mutate(stream, "wrap_mul(4145000, 8)", "wrap_mul(4130600, 8)", "zero source.*overlaps response")
            mutate(stream, "wrap_mul(4130200, 8), 1024", "wrap_mul(4130201, 8), 1024", "clear_request")
            mutate(stream, "size > 65536", "size > 121073", "retry length.*overlaps request")
            mutate(reuse, "= 20003;", "= 20002;", "SPLICE.*overlaps")
            mutate(reuse, "= 20005;", "= 20004;", "RESIZES.*overlaps")
            mutate(reuse, "= 20006;", "= 20005;", "OLD_FIRST.*overlaps")
            mutate(reuse, "= 20006;", "= 16000;", "cache and transfer cells must be discarded")
            mutate(reuse, "set(OLD_FIRST, cursor())", "set(OLD_FIRST, cell(29))", "check_declarations")
            mutate(reuse, "first == cell(OLD_FIRST)", "first == add(cell(29), 1)", "compatible_program")
            mutate(reuse, "add(sub(cell(4), first), 1)", "add(sub(cell(4), first), 2)", "remember_program")
            mutate(reuse, "= 225000;", "= 224686;", "cached source order.*overlaps cached declarations")
            mutate(reuse, "mul(end, 2097152)", "mul(end, 2097153)", "relocate_program")
            mutate(reuse, "21000 * 8", "21000 * 1", "OLD_TEXT")
            mutate(reuse, "21000 * 8", "22000 * 8", "cached tokens.*overlaps cached text")
            mutate(reuse, "= 110000;", "= 95000;", "cached declarations.*overlaps cached tokens")
            mutate(reuse, "= 1721016;", "= 1721000;", "stale body frame")
            mutate("tools/ocheck/builder.oil", "bf00000210", "bf00000110", "restart span")
            mutate("tools/ocheck/builder.oil", "4000a2d2010180d2", "4000a2d2000180d2", "restart span")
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
            mutate(mac + "literals.oil", "set(1718796,", "set(1718797,", "literal: expected")
            mutate(mac + "literals.oil", "sub(cell(50), start)", "cell(50)", "literal: expected")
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
    def guarded_source(self, d, run, test, source, strict, root, *, checked=False):
        mode = "--checked" if checked else ("strict-" if strict else "ordinary-") + test
        proc = run(d / "linux", mode, source=source.encode())
        # Even an ordinary header must disable a stale loop candidate.
        *cells, data = proc.stdout.split(b"\n", 18)
        expected = root if strict else [42] * 6 + [0] + [42] * 9
        self.assertEqual(list(map(int, cells)), [42, *expected, 42], (mode, source[-120:]))
        return data

    def check_capture(self, d, run):
        writer = 1 << 13
        capture = 1 << 14
        callback = 1 << 15

        def probe(source, state, arities, incoming, *, bounds=None, **operands):
            if bounds is None:
                bounds = state[1:] if state[0] != 2 else (42, 42)
            for strict in (False, True):
                root = root_words(bounds=bounds, incoming=incoming, **operands)
                data = self.guarded_source(d, run, "capture", source, strict, root)
                row = state if strict else (42, 42, 42)
                flags = arities if strict else [n & ~(capture | writer) for n in arities]
                self.assertEqual(list(map(int, data.split())), [42, *row, 42, *flags], (strict, source))

        main = "fn main()->unit needs{native,stdout}{"
        begin = "let _discard_b=capture_begin(4194301,3);"
        end = "let _discard_e=capture_end();"
        output = 'let msg="a\\n";print(msg);'
        active = main + begin + output
        bounds = (4194301, 3)
        probe(main + "}", (0, 42, 42), [0], 3)
        probe(main + begin + "}", (3, 4194301, 3), [capture], 3)
        probe(active + "}", (6, 4194301, 3), [capture], 6)
        probe(active + "let _discard_n=capture_begin(0,1);}", (6, 4194301, 3), [capture], 6)
        probe(active + "write(0)}", (7, 4194301, 3), [capture], 7)
        probe(active + end + "}", (0, 4194301, 3), [writer | capture], 0, bounds=bounds)
        probe(active + "process_exit(0);" + end + "}", (2, 4194301, 3), [writer | capture], 6)
        probe(active + "match (capture_end()){ok(n){}err(e){}}}", (0, 4194301, 3),
              [writer | capture], 0, bounds=bounds)
        # A new header clears the state and all dependency flags. A
        # forward call also restarts with an idle row despite stale payload.
        idle = "fn idle()->unit{}"
        probe(active + "}" + idle, (0, 4194301, 3), [capture, 0], 0)
        probe(active + "idle()}" + idle, (6, 4194301, 3), [0, capture], 6)
        probe(active + end + "}" + idle, (0, 4194301, 3), [writer | capture, 0], 0, bounds=bounds)

        # A single traversal reaches the last byte. With a second visit
        # the last store would overflow and must invalidate the entire fill.
        for count, fill in [(1, ((WORKSPACE - 1) << 32 | 1, (1 << 32) | 255)), (2, (0, 0))]:
            start = WORKSPACE - count
            init = f"for i in range({count}){{let x=packed_set({start}+i,255+i);}};"
            probe(main + init + "}", (0, 42, 42), [writer], 3, fill=fill)

        # Populate all parts of the row together. A commit clears byte
        # facts, so initialize the periodic range and recent stores last.
        stores = "let c=packed_copy(10,20,3);let a=packed_set(5,1);let b=put_cell(6,2);"
        init = f"for i in range(4){{let x=packed_set({WORKSPACE - 4}+i,252+i%4);}};"
        recent = "".join(f"let k{i}=packed_set({i},{i});" for i in range(4))
        probe(main + stores + begin + output + end + init + recent + "}", (0, 4194301, 3),
              [writer | capture], 0, copy=copy_row(10, 20, 3), second=(3, 6, 0),
              fill=(((WORKSPACE - 4) << 32) | 4, (252 << 48) | (5 << 32)),
              recent=[byte_entry(i, i) for i in (3, 2, 1)], bounds=bounds)

        # One extra stack word, plus all three flags in the same descriptor.
        # Keep a live operand across the call so a wrong discard is visible.
        program = ("fn id(n:u64)->u64{n}"
                   "fn both(f:fn(u64)->u64,x:result)->u64 needs{native,stdout}{" +
                   begin + output + end + "match x{ok(n){f(n)}err(e){e}}}" +
                   main + "print(wrap_add(100,both(id,ok(42))));print(cell(4194303))}")
        flags = callback | capture | writer
        probe(program, (0, 4194301, 3), [1, flags | 258, flags], 0, bounds=bounds)
        path = d / "capture.oil"
        path.write_text(program)
        for mode, flags in [("ordinary", ()), ("strict", ("--strict-borrows",))]:
            app = d / f"capture-{mode}"
            run(d / "stage", "check", "--json", "--must-use", *flags, path)
            run(d / "stage", "build", "--must-use", *flags, path, "-o", app)
            self.assertEqual(run(app).stdout, b"142\n10\n")

        # A rejected body with a pending commit must not poison the
        # next function. Only the later, complete capture overlaps.
        recovery = ("fn bad()->bool needs{native,stdout}{" + begin + output + "0}"
                    "fn idle()->unit needs{native,stdout}{borrow v=packed_slice(33554431,1);" + end + "}" +
                    active + "borrow v=packed_slice(33554431,1);" + end + "}")
        path.write_text(recovery)
        for compiler in ("stage", "darwin"):
            proc = run(d / compiler, "check", "--json", "--all", "--must-use", "--strict-borrows", path, status=2)
            issues = json.loads(proc.stdout)["diagnostics"]
            self.assertEqual([(issue["message"], issue["byte"]) for issue in issues], [
                ("return type mismatch", recovery.index("bad")),
                ("write overlaps borrowed slice", recovery.rindex("capture_end")),
            ])
        print("Verified capture row, header reset, arity flags and executable stack cleanup")

    def check_areas(self, c, d, run):
        # Guard both ends of every area, including the gaps between
        # region tables. Frame 32 has no region row and must not touch
        # the adjacent summary, even when passed all sixteen arguments.
        def probe(source, *, strict=True, capture=0):
            mode = "strict-areas" if strict else "ordinary-areas"
            out = run(d / "linux", mode, source=source.encode()).stdout
            count, order, data = out.split(b"\n", 2)
            areas = [(1598599, 1599981), (1719879, 1719948), (1729219, 1730001), (1718811, 1718814)]
            size = sum(end - start for start, end in areas)
            words = struct.unpack(f"<{size}Q", data)
            cells = dict(zip((i for start, end in areas for i in range(start, end)), words))
            for start, end in areas:
                self.assertEqual((cells[start], cells[end - 1]), (42, 42), (mode, start))
            for gap in [range(1598608, 1598620), range(1598684, 1598700)]:
                self.assertEqual([cells[i] for i in gap], [42] * len(gap))
            self.assertEqual(cells[1718812], capture if strict else 42)
            if not strict:
                self.assertEqual({i: x for i, x in cells.items() if x != 42}, {1598600: 0})
            return int(count), int(order), cells

        main = "fn main()->unit{}"
        regions = (ROOT / "lib/regions/regions.oil").read_text() + "\n"
        # Count the library's descriptors on the actual host. Its internal
        # helpers do not consume a region entry before the user's first one.
        baseline, _, cells = probe(regions + main)
        first = c.fn_base + (baseline - 1) * 7
        self.assertEqual(cells[1598601], 1599212)
        self.assertTrue(all(cells[i] == 42 for i in range(1599212, 1599980)))
        params = ",".join(f"p{i}:u64" for i in range(16))
        echo = f"fn echo({params})->u64{{p15}}"
        pad = "".join(f"let a{i}=p15;" for i in range(48))
        full = regions + main + f"fn last({params})->u64{{{pad}a47}}"
        probe(full, strict=False)
        _, _, cells = probe(full)
        refs = [i << 32 for i in range(1, 17)] + [16 << 32] * 48
        for start in (1598620, 1719880):
            self.assertEqual([cells[start + i] for i in range(64)], refs)
        self.assertEqual((cells[1598605], cells[1719944]), (refs[-1], refs[-1]))

        args = list(range(1, 17))
        for depth in (29, 30):
            call = "(" * depth + "echo(" + ",".join(map(str, args)) + ")" * (depth + 1)
            _, _, cells = probe(regions + echo + f"fn main()->unit{{let x={call};}}")
            self.assertEqual([cells[i] for i in range(1599196, 1599212)], args if depth == 29 else [42] * 16)
            self.assertEqual([cells[i] for i in range(1599212, 1599215)], [first, 1599215, refs[-1]])

        # 256 triples. With two left, the write fills both. With one
        # left, a write cannot fit and the following return reuses it.
        identities = [f"fn id{i}(p:u64)->u64{{p}}" for i in range(255)]
        writer = "fn setkey(k:u64)->result needs{native}{region_put(k,17,1)}"
        for n in (254, 255):
            count, _, cells = probe(regions + "".join(identities[:n]) + writer + echo + main)
            self.assertEqual(count, baseline + n + 2)
            expected = [word for i in range(n) for word in (first + 7 * i, 1599215 + 3 * i, 1 << 32)]
            if n == 254:
                expected.extend([first + 7 * n, 1599980, 0, 1 << 32, 17, 1])
            else:
                expected.extend([first + 7 * (n + 1), 1599980, refs[-1]])
            self.assertEqual([cells[i] for i in range(1599212, 1599980)], expected)
            self.assertEqual((cells[1598601], cells[1598602]), (1599980, 1599983))

        # First reserve one node tentatively, then discard it on entry
        # to the next body. The stale node must not advance either cursor.
        unused = "fn unused(b:bool,u:slice,v:slice)->unit{let x=if b{u}else{v};}"
        node = [2, 1 << 32, 2 << 32, 3 << 32, 0]
        for suffix, cursors in [(unused, (1729220, 1729225)), (unused + "fn idle()->unit{}", (1729220, 1729220))]:
            _, _, cells = probe(main + suffix)
            self.assertEqual((cells[1719945], cells[1719946]), cursors)
            self.assertEqual([cells[i] for i in range(1729220, 1729225)], node)
        # 156 five-cell nodes fill the gap up to the first plan.
        for n in (156, 157):
            _, order, cells = probe("".join(pick(i) for i in range(n)) + main)
            self.assertEqual(order, 2)
            self.assertEqual((cells[1719945], cells[1719946]), (1730000, 1730000))
            self.assertEqual([cells[i] for i in range(1729220, 1730000)], node * 156)

        # Check the standalone header, including modes that share the
        # same first two count fields. A second event leaves it intact.
        begin = "fn main()->unit needs{native,stdout}{let _discard_b=capture_begin(7,3);"
        end = "let _discard_e=capture_end();"
        first_event = begin + "write(1);" + end
        probe(first_event + "}", strict=False)
        probe(first_event + "let _discard_b2=capture_begin(5,2);write(2);}", capture=capture_header(4, 4))
        probe(first_event + "}fn idle()->unit{}", capture=0)
        probe(begin + "write(1);if cell(0)==1{" + end + "}}", capture=capture_header(4, 4, 2))
        probe(begin + "for i in range(18446744073709551615){write(1)};}",
              capture=capture_header(4194308, 4194308, 1))
        # A two-byte iteration can commit at most two cells into an
        # odd capacity of three. The incoming capture can fit all seven.
        probe(begin + "for i in range(cell(0)&7){write(12)};}",
              capture=capture_header((1 << 23) | 5, (1 << 23) | 17, 1))
        print("Verified alias nodes, region arguments and entries, and guarded capture headers")

        # The rejected body consumes the last available space on its
        # attempt. Its successor needs that same space for a different
        # summary. Check both disjoint and overlapping calls after recovery.
        alias = ("".join(pick(i) for i in range(155)) +
                 "fn bad(b:bool,x:slice,y:slice)->bool{if b{x}else{y}}" + pick(155))
        region = (regions + "".join(identities[:254]) +
                  "fn bad(k:u64)->bool needs{native}{region_put(k,0,1)}"
                  "fn good(k:u64)->result needs{native}{region_put(k,1,1)}")
        dynamic = ("fn bad(n:u64)->bool needs{native}{packed_copy(77,2,n)}"
                   "fn good(n:u64)->u64 needs{native}{packed_copy(76,2,n)}")
        for fn, flag, at, loan in [("clear", "false", 72, 78), ("main", "true", 73, 77)]:
            prefix = f"fn {fn}()->unit needs{{native}}{{"
            alias += (prefix + f"borrow view=pick155({flag},packed_slice(77,1),packed_slice(78,1));"
                      "let x=packed_set(77,1);}")
            region += (prefix + "match region_open(72,2){ok(key){" + f"borrow v=packed_slice({at},1);"
                       "let _discard_r=good(key);}err(e){}}}")
            dynamic += prefix + f"borrow v=packed_slice({loan},1);let x=good(wrap_add(1,cell(0)&1));}}"
        overlap = "write overlaps borrowed slice"
        uncertain = "cannot prove helper write disjoint from borrowed slice"
        for name, source, site, error in [
            ("alias", alias, "packed_set", overlap), ("region", region, "good(", overlap),
            ("dynamic", dynamic, "good(", uncertain),
        ]:
            path = d / f"recovery-{name}.oil"
            path.write_text(source)
            for compiler in ("stage", "darwin"):
                for flag in ("--strict-borrows", "--checked"):
                    expected = [("return type mismatch", source.index("fn bad(") + 3)]
                    if flag == "--checked" or error == overlap:
                        expected.append((error, source.rindex(site)))
                    proc = run(d / compiler, "check", "--json", "--all", "--must-use", flag, path, status=2)
                    issues = json.loads(proc.stdout)["diagnostics"]
                    self.assertEqual([(i["message"], i["byte"]) for i in issues], expected, (name, compiler, flag))
        print("Verified alias, region and dynamic transfer recovery with exact diagnostic offsets")

    def check_summaries(self, c, d, run):
        # Use descriptor order, independently of loan_pairs() in the compiler.
        # The non-callback graph does not touch these rows before publication.
        untouched = (42, 42, 42)
        empty = (0, 0, 0)
        builtins = len(c.builtins)

        def probe(program, strict, *, root=(0, 42, 42), source=None, checked=False, cursors=(1950799, 1950799),
                  state=None, stores=(), windows=(), **operands):
            if source is None:
                source = "".join(body for body, _ in program)
            output = self.guarded_source(d, run, "rows", source, strict, root_words(root, **operands), checked=checked)
            count, order, first, guard, profile, saved, tentative, must_use, data = output.split(b"\n", 8)
            rows = [untouched] * c.functions
            start = 0
            if strict:
                for i, (_, row) in enumerate(program, builtins):
                    if row != empty and not start:
                        start = c.fn_base + i * 7
                    if start:
                        rows[i] = row
            self.assertEqual(list(map(int, (count, order, first, guard))),
                             [builtins + len(program), 2 if start else 0, start, 42])
            self.assertEqual((int(profile), int(must_use)), (int(checked), int(checked)))
            self.assertEqual((int(saved), int(tentative)), cursors if strict else (42, 42))
            # 1950192..1950798, followed by the guard at 1950799,
            # all function rows and the upper guard at 1999952.
            arena = struct.unpack_from("<607Q", data)
            self.assertEqual(arena[0], 0 if start else 42)
            if state is not None:
                self.assertEqual(arena[1:8], state)
            cells = tuple(word for store in stores for word in store)
            self.assertEqual(arena[8:8 + len(cells)], cells)
            self.assertEqual(arena[len(arena) - len(windows):], windows)
            words = struct.unpack(f"<{3 * c.functions + 2}Q", memoryview(data)[len(arena) * CELL:])
            self.assertEqual((words[0], words[-1]), (42, 42))
            for i, expected in enumerate(rows):
                offset = 1 + 3 * i
                self.assertEqual(words[offset:offset + 3], expected, (strict, i))
            return source

        # A conditional store cannot start publication. After the first
        # published row, even an empty body must clear all three words.
        skip = "fn skip()->unit needs{native}{if true {let x=packed_set(7,1);}}"
        probe([(skip, empty), ("fn main()->unit needs{native}{skip()}", empty)], True)
        # A helper freezes its first commit. A relay adds its own prefix
        # without interpreting the count as a symbolic store address.
        close = 'fn close()->unit needs{native,stdout}{write("ab");let _discard_e=capture_end();write(1)}'
        relay = 'fn main()->unit needs{native,stdout}{write("x");close()}'
        probe([(close, (capture_header(0, 5), 0, 0)), (relay, (capture_header(0, 6), 0, 0))],
              True, bounds=(0, 0))
        # The incoming count includes the caller's prefix. The local
        # count only includes output after the helper's own begin.
        emit = 'fn emit()->unit needs{stdout}{write("ab")}'
        end = "let _discard_e=capture_end();"
        params = ",".join(f"p{i}:u64" for i in range(16))
        symbolic = (15 << 32, 16 << 32)
        concrete = (WORKSPACE // CELL - 2, 2)
        call = "fn main()->unit needs{native,stdout}{commit(" + "0," * 14 + "4194302,2)}"
        for before, incoming in [('write("x")', 6), ("write(cell(0))", UNKNOWN_OUTPUT)]:
            commit = (f"fn commit({params})->unit needs{{native,stdout}}{{{before};"
                      f"let _discard_b=capture_begin(p14,p15);emit();{end}}}")
            header = capture_header(5, incoming)
            probe([(emit, (130, 5, 0)), (commit, (header, *symbolic)), (call, (header, *concrete))],
                  True, bounds=concrete)

        # Read the last legal five-word pointer from a returned view.
        # With no space for the next node, the following row is empty.
        picks = [(pick(i), (132, (1 << 61) | ((1729220 + 5 * i) << 32) | (1 << 31), 0))
                 for i in range(156)]
        probe(picks + [(pick(156), empty), ("fn main()->unit{}", empty)], True)
        # A fold must preserve its base and body cursor across the loop.
        # Its independent output slot can encode a sixteenth count formal.
        fold = ("fn step(x:u64)->u64 needs{native}{let dest=fold i in range(3) with pos=x"
                "{wrap_add(pos,2)};packed_set(dest,90)}")
        probe([(fold, (1, (1 << 32) | 6, 0)), ("fn main()->unit{}", empty)], True)
        linear = (f"fn fill({params})->unit needs{{stdout}}{{let dest=fold i in range(p15) with pos=p14"
                  "{write(1);wrap_add(pos,2)};}")
        probe([(linear, (130, (1 << 25) | (16 << 20) | (1 << 10), 0)), ("fn main()->unit{}", empty)], True)

        # Inline capture storage retains the first event when a second
        # one forces a transcript. Bit 9 prevents a second replay.
        twice = ("fn main()->unit needs{native,stdout}{let _discard_b=capture_begin(7,3);write(1);" +
                 end + "let _discard_b2=capture_begin(5,2);write(2);}")
        probe([(twice, (518, 1950200, 1950206))], True, bounds=(7, 3),
              stores=[(capture_header(4, 4), 7, 3), (capture_header(4, 0, 1), 5, 2)])

        # Transfer intervals have two 26-bit lanes. The last valid
        # count, the clamped upper bound and bit 63 must stay distinct.
        prefix = "fn main()->unit needs{native}{"
        dynamic = prefix + "let n=packed_copy(wrap_add(10,cell(1)&3),20,wrap_add(2,cell(2)&3));}"
        edge = prefix + f"let n=packed_copy(0,0,if cell(0)==1{{{WORKSPACE}}}else{{{WORKSPACE + 1}}});}}"
        unknown = prefix + "let n=packed_copy(0,0,cell(0));}"
        conditional = prefix + "if cell(0)==1{let n=packed_copy(12,42,cell(0)&3);}}"
        for source, row, checked in [
            (dynamic, copy_row(interval(10, 13), 20, interval(2, 5)), False),
            (edge, copy_row(0, 0, interval(WORKSPACE, WORKSPACE + 1)), False),
            (unknown, copy_row(0, 0, interval(0, WORKSPACE + 1)), True),
            (conditional, ((1 << 63) | (interval(0, 3) << 8) | 5, 12, 42), True),
            ("fn main()->unit needs{native,stdin}{let _discard_r=packed_read(70,cell(0)&3);}",
             ((interval(0, 3) << 8) | 7, 70, 0), False),
            (prefix + "let n=packed_remove(12,cell(0)&3,64);}", ((interval(0, 3) << 8) | 8, 12, 64), False),
            (prefix + 'let _discard_n=bytes_to_cells("A",1,wrap_add(1,cell(0)&3));}', ((1 << 8) | 9, 1, interval(1, 4)), False),
        ]:
            probe([(source, row)], True, checked=checked, root=row, stores=[row])

        # Pack the last formal as a byte value in both headers. After
        # substitution the highest possible slice base sets bit 63.
        params = ",".join(f"p{i}:u64" for i in range(14))
        two = (f"fn two({params},s:slice,x:u64)->unit needs{{native}}{{"
               "let _discard_a=slice_put(s,p13,x);let b=packed_set(wrap_add(p12,2),x);}")
        pair = (68 | (16 << 8) | (15 << 39), (14 << 25) | (((13 << 25) | 2) << 32), 1 | (16 << 8))
        probe([("fn main()->unit{}", empty), (two, pair)], True, second=(1 | (16 << 8), (13 << 32) | 2, 0))
        call = "fn main()->unit needs{native}{two(" + "0," * 12 + "5,0,packed_slice(33554431,1),255)}"
        resolved = (68 | (1 << 13) | ((WORKSPACE - 1) << 39), 7 << 32, 1)
        probe([(two, pair), (call, resolved)], True, second=(1, 7, 0))
        # Slot 63 forwards the sixteenth parameter, not its own index.
        pad = "".join(f"let n{i}=0;" for i in range(47))
        args = ",".join(f"p{i}:u64" for i in range(16))
        alias = (f"fn alias({args})->u64 needs{{native}}{{{pad}let pos=wrap_add(p15,1);"
                 "packed_set(wrap_add(pos,2),p0)}")
        probe([("fn main()->unit{}", empty), (alias, (257, (16 << 32) | 3, 0))], True)
        params = ",".join(f"p{i}:slice" for i in range(16))
        calls = "".join(f"compare(p{j},p{i});" for i in range(16) for j in range(i))
        # Every earlier parameter is paired with each later one. These
        # masks take precedence over a store staged in the same body.
        compare = "fn compare(borrow a:slice,b:slice)->unit{}"
        program = [
            (skip, empty),
            ("fn byte_at(i:u64,x:u64)->u64 needs{native}{packed_set(wrap_add(i,7),x)}",
             (1 | (2 << 8), (1 << 32) | 7, 0)),
            ("fn word_at()->u64 needs{native}{packed_put_word(11,42)}", (2, 11, 0)),
            ("fn cell_at(i:u64)->u64 needs{native}{put_cell(i,42)}", (3, 1 << 32, 0)),
            (compare, empty),
            (f"fn pairs({params})->unit needs{{native}}{{let x=packed_set(7,1);{calls}}}", ALL_PAIRS),
            ("fn quit()->unit needs{native}{process_exit(0);let x=packed_set(7,1);}", empty),
        ]

        # The last writer sets bit 63 of word three without overwriting
        # any of the 120 pairs. A different index must leave it alone.
        marked = (f"fn marked({params})->unit needs{{native}}{{{calls}borrow v=p14;"
                  f"let _discard_x=slice_put(p15,{WORKSPACE - 1},1);let _discard_y=slice_put(p13,0,1);}}")
        probe([("fn main()->unit{}", empty), (compare, empty),
               (marked, paired_row(ALL_PAIRS, 1 << 14, 1 << 15, WORKSPACE - 1))], True, second=(4, 0, 14 << 32))
        probe([("fn main()->unit{}", empty), (compare, empty),
               (marked, paired_row(ALL_PAIRS, 1 << 14, 1 << 15, WORKSPACE - 1, incomplete=True))],
              True, checked=True, second=(4, 0, 14 << 32))
        # Reverse the endpoints in a forwarding call. The pair stays
        # fixed but the reader and writer masks must trade places.
        flip = "fn flip(b:slice,a:slice,i:u64)->result needs{native}{edge(a,b,i)}"
        pair = (1 << 8, 0, 0)
        probe([(EDGE, paired_row(pair, 1, 2, 0, 3)), (flip, paired_row(pair, 2, 1, 0, 3)),
               ("fn main()->unit{}", empty)], True)

        # A pure wrapper publishes a tag and a relative span, unless a
        # parameter pair already needs the three words. A position in a
        # different variant must not be mistaken for an absolute span.
        relative = 16 * PARAM
        for view, span in [("p15", relative), ("subslice(p15,1,1)", relative | (1 << 32) | 1),
                           (f"subslice(p15,0,{WORKSPACE})", relative | WORKSPACE),
                           ("subslice(subslice(p15,0,2),0,1)", 0)]:
            row = (128, 8 * TAG | span, 0) if span else empty
            probe([(EVENT + "fn main()->unit{}", empty), (wrapper(view), row)], True)
        probe([(EVENT + "fn main()->unit{}", empty), (compare, empty),
               ("fn both(a:slice,b:slice)->Event{compare(a,b);Event.H(b)}", pair),
               ("fn scalar()->Event{Event.G(7)}", empty)], True)

        # The first pass leaves a candidate before a forward call.
        # Ordering compiles idle first. It must not start publication.
        idle = "fn idle()->unit{}"
        direct = "let x=packed_copy(13,29,3);"
        copy = copy_row(13, 29, 3)
        forward = prefix + direct + "idle()}"
        probe([(idle, empty), (forward, copy)], True, root=copy, source=forward + idle)
        # The following header clears the tag, leaving the two payload
        # words stale. Empty descriptors still publish three zeroes.
        probe([(prefix + direct + "}", copy), (idle, empty)], True, root=(0, 13, 29))

        # All 32 steps fit. Only the first handler gets the original
        # input. The final selector is adjacent to the recovery width.
        handler = ("fn fire(i:u64,pad:u64,x:u64)->result needs{native}{ok(packed_set(i,x))}",
                   (1 | (3 << 8), 1 << 32, 0))
        plan = "recover(" * 31 + "defer(fire,31)" + ",fire)" * 31
        probe([handler, (prefix + f"let p={plan};let _discard_r=run(p,29,1);}}", (1, 31, 0))], True)

        # An ineligible copy leaves the row available. Two eligible
        # writes publish a transcript while the root keeps its first copy.
        invalid = (f"let a=packed_copy(7,{WORKSPACE - 1},2);let b=packed_copy({WORKSPACE},9,1);"
                   f"let c=packed_copy(7,9,0);if true {{{direct}}};")
        probe([(prefix + invalid + "}", empty)], True)
        entire = copy_row(0, 0, WORKSPACE)
        probe([(prefix + f"let x=packed_copy(0,0,{WORKSPACE});}}", entire)], True, root=entire)
        twice = prefix + invalid + direct + "let y=packed_copy(21,39,4);}"
        probe([(twice, (6, 1950200, 1950206))], True, root=copy, stores=[copy, copy_row(21, 39, 4)])
        fixed = "let y=packed_set(17,1);"
        recent = [byte_entry(17, 1)]
        probe([(prefix + direct + fixed + "}", (6, 1950200, 1950206))], True, root=copy, recent=recent,
              stores=[copy, (1, 17, 0)])
        probe([(prefix + fixed + direct + "}", (6, 1950200, 1950206))], True, stores=[(1, 17, 0), copy])
        # Replaying a mixed row appends after the published end. A checked
        # relay must preserve uncertainty even with no triples of its own.
        mixed = "fn mixed()->unit needs{native}{" + direct + fixed + "}"
        probe([(mixed, (6, 1950200, 1950206)), (prefix + "mixed()}", (6, 1950206, 1950212))],
              True, checked=True, root=copy, stores=[copy, (1, 17, 0)] * 2)
        opaque = "fn opaque()->unit needs{native}{let n=packed_set(cell(0),1);}"
        incomplete = (262, 1950200, 1950200)
        probe([(opaque, incomplete), (prefix + "opaque()}", incomplete)], True, checked=True,
              state=(0, 0, 0, 1950200, 1950200, 3, 1))
        # Only the third word has a pair. It wins even with both candidates
        # staged, and the root operand row still holds the original copy.
        for store in ("", fixed):
            paired = f"fn paired({params})->unit needs{{native}}{{{direct}{store}compare(p14,p15)}}"
            probe([("fn main()->unit{}", empty), (compare, empty), (paired, (0, 0, 1 << 62))],
                  True, root=copy, recent=recent if store else [])

        # 199 triples and one nested bound use all 599 cells. The
        # sixteenth formal needs bit 30 beside the pointer marker in bit 31.
        # Both allocation orders must allow equality of the cursors.
        start, end = 1950200, 1950797
        pointer = (end << 32) | (1 << 31) | (16 * PARAM)
        bound = ((2 << 32) | (16 * PARAM) | 2, 6)
        view = "subslice(subslice(p15,1,5),1,2)"
        last_write = f"slice_put({view},0,35)"
        writer = f"fn window({params})->result needs{{native}}{{"
        step = (1, 7, 0)
        single = (4, 0, pointer)
        step_fn = "fn step()->unit needs{native}{let n=packed_set(7,1);}"
        base = [("fn main()->unit{}", empty), (step_fn, step)]
        full_window = writer + "step();" * 198 + last_write + "}"
        stores = [step] * 198 + [single]
        probe(base + [(full_window, (6, start, end))], True, second=step, stores=stores, windows=bound,
              cursors=(end, end), state=(0, 0, pointer, end, end, 199 * 8 | 5, 0))
        # Neither a 200th triple nor a second descending pair can displace
        # the last write. Bit 8 records the missing effect for checked calls.
        for extra, stage, flags, unknown in [
            ("step();", (0, 7, 0), 200 * 8 | 7, 0),
            (f"let _discard_y={last_write};", (0, 0, pointer), 199 * 8 | 7, 1),
        ]:
            over = writer + "step();" * 198 + f"let _discard_x={last_write};" + extra + "ok(1)}"
            probe(base + [(over, (262, start, end))], True, checked=True, second=step, stores=stores,
                  windows=bound, cursors=(end, end), state=(*stage, end, end, flags, unknown))
        bulk = ("fn bulk()->unit needs{native}{" + "step();" * 199 + "}", (6, start, end))
        window = (writer + last_write + "}", single)
        # A compact row commits only the bound. Its tentative triple can
        # be overwritten, or fail to fit when the triple list is already full.
        probe(base + [window, bulk], True, second=step, stores=[step] * 199, windows=bound,
              cursors=(end, end), state=(0, 7, 0, end, end, 199 * 8 | 1, 0))
        probe(base + [bulk, window], True, checked=True, second=(0, 7, 0), stores=[step] * 199, windows=bound,
              cursors=(end, end), state=(0, 7, 0, end, end, 8 | 4 | 2, 1))
        # A header after a tentative window without a published write
        # rewinds both cursors but need not clear the old payload.
        unused = f"fn unused({params})->unit needs{{native}}{{let v={view};}}"
        probe(base + [(unused, empty)], True, cursors=(1950799, end), windows=bound,
              state=(0, 0, 0, start, start, 0, 0))
        probe(base + [(unused, empty), (idle, empty)], True, cursors=(1950799, 1950799), windows=bound,
              state=(0, 0, 0, start, start, 0, 0))

        # Replay the final triple at the exact boundary. A five-byte
        # source fits the composed window but fails its original request.
        path = d / "window.oil"
        overlap = "write overlaps borrowed slice"
        unknown = "cannot prove helper write disjoint from borrowed slice"
        for loan, size, strict_error, checked_error in [
            ("14,1", 6, overlap, overlap),
            ("14,1", 5, None, None),
            ("14,0", 6, None, None),
            ("cell(0),1", 6, None, unknown),
        ]:
            source = (step_fn + full_window + prefix + f"borrow v=packed_slice({loan});"
                      "let _discard_n=window(" + "packed_slice(0,1)," * 15 + f"packed_slice(12,{size}));}}")
            path.write_text(source)
            for compiler in ("stage", "darwin"):
                for flags, error in [(("--must-use", "--strict-borrows"), strict_error), (("--checked",), checked_error)]:
                    proc = run(d / compiler, "check", "--json", *flags, path, status=2 if error else 0)
                    issues = json.loads(proc.stdout)["diagnostics"]
                    self.assertEqual([(issue["message"], issue["byte"]) for issue in issues],
                                     [(error, source.rindex("window("))] if error else [], (compiler, flags, loan, size))

        # The penultimate descriptor uses the last three formal positions.
        # Substitution in main puts nonzero values in all three final cells.
        formals = ",".join(f"p{i}:u64" for i in range(14))
        tail = [
            (f"fn writer({formals},s:slice,x:u64)->result needs{{native}}{{slice_put(s,wrap_add(p13,2),x)}}",
             (4 | (16 << 8), (14 << 32) | 2, 15 << 32)),
            ("fn main()->unit needs{native}{skip();let _discard_n=writer(" + "0," * 13 +
             "1,packed_slice(10,4),255);}", (4, 3, (10 << 32) | 4)),
        ]
        probe(program + tail, False)
        available = c.functions - builtins - len(program) - len(tail)
        program.extend((f"fn idle{i}()->unit{{}}", empty) for i in range(available))
        full = probe(program + tail, True)
        # Keep the largest formal number above the count addend and kind.
        # Substitution fills all three words of the last descriptor again.
        params = ",".join(f"p{i}:u64" for i in range(16))
        mover = (f"fn mover({params})->u64 needs{{native}}{{"
                 "packed_copy(wrap_add(p13,1),wrap_add(p14,2),wrap_add(p15,3))}")
        symbolic = copy_row((14 << 32) | 1, (15 << 32) | 2, (16 << 32) | 3)
        probe([("fn main()->unit{}", empty), (mover, symbolic)], True, root=symbolic)
        concrete = copy_row(13, 29, 6)
        moved = [(mover, symbolic), (prefix + "let n=mover(" + "0," * 13 + "12,27,3);}", concrete)]
        probe(moved, False)
        probe(program + moved, True, root=concrete)
        path = d / "full.oil"
        path.write_text(full + "fn extra()->unit{}")
        for flags in [(), ("--strict-borrows",)]:
            proc = run(d / "stage", "check", "--json", *flags, path, status=2)
            issues = json.loads(proc.stdout)["diagnostics"]
            self.assertEqual([issue["message"] for issue in issues], ["too many functions"])

        # The rejected body had already staged a store. The next successful
        # descriptor must not inherit it, but the following writer must work.
        for write in ("packed_set(31,1)", "packed_copy(30,9,2)"):
            recovery = (f"fn bad()->bool needs{{native}}{{{write}}}"
                        "fn idle()->unit needs{native}{}"
                        f"fn good()->u64 needs{{native}}{{{write}}}"
                        "fn main()->unit needs{native}{borrow v=packed_slice(31,1);idle();let k=good();}")
            path.write_text(recovery)
            for compiler in ("stage", "darwin"):
                for flags in [(), ("--strict-borrows",)]:
                    proc = run(d / compiler, "check", "--json", "--all", "--must-use", *flags, path, status=2)
                    issues = json.loads(proc.stdout)["diagnostics"]
                    expected = [("return type mismatch", recovery.index("bad"))]
                    if flags:
                        expected.append(("write overlaps borrowed slice", recovery.rindex("good")))
                    self.assertEqual([(issue["message"], issue["byte"]) for issue in issues], expected)
        print(f"Verified {c.functions} summary rows, 120 pairs, fixed stores, copies, shared arena limits and recovery")

    def check_spans(self, c, d, run):
        # Mirror the guarded dumps in linux.oil. Untouched entries retain
        # the marker, including anonymous slots in a multiword binding.
        def probe(source, strict, local, *, length=42, loans=(), fields=(), last_call=(), caller=(), ordered=False,
                  root=(0, 42, 42), incoming=3, **operands):
            data = self.guarded_source(d, run, "spans", source, strict, root_words(root, incoming=incoming, **operands))
            # Ordering clears pending initials 160..192. None is an ASCII name.
            tail = 0 if ordered else 42
            expected = [2 if ordered else 0, 0, length, 42, *local, *loans, *([42] * (64 - len(loans))), 42,
                        42, *fields, *([42] * (128 - len(fields))), 42,
                        42, *last_call, *([42] * (3 - len(last_call))), 42,
                        *caller, *([tail] * (32 - len(caller))), tail]
            self.assertEqual(list(map(int, data.split())), expected, (strict, source[-80:]))

        main = "fn main()->unit needs{native,stdout}{"
        full = "".join(f"borrow v{i}=packed_slice({i},1);" for i in range(64))
        source = main + full + 'print("a\\n")}'
        rows = [(i << 32) | 1 for i in range(64)]
        probe(source, False, [0] * 64)
        probe(source, True, rows, length=2, loans=rows, incoming=6, ordered=True)

        # Initialize every bytes slot before any loan. An empty literal has
        # encoded length one. The adjacent loan stack must remain untouched.
        aliases = 'let b0:bytes="";let b1="a\\n";' + "".join(
            f"let b{i}=((b{i-2}));" for i in range(2, 64))
        probe(main + aliases + "}", False, [42] * 64)
        probe(main + aliases + "}", True, [1, 3] * 32, length=2, ordered=True)

        # A selected u64 keeps its position when the integer interval
        # widens. Unknown, zero, one-past-end and MAX must stay distinct.
        positions = ("fn flag()->bool{true}" + main +
                     "let zero=if true {0} else {9};"
                     f"let last=if false {{0}} else {{{WORKSPACE - 1}}};"
                     f"let edge=if true {{{WORKSPACE}}} else {{0}};"
                     "let huge=if true {18446744073709551615} else {0};"
                     "let unknown=if flag(){last}else{zero};"
                     "let same=if flag(){last}else{last};"
                     "let fresh=7;" + "".join(f"let a{i}=same;" for i in range(57)) + "}")
        probe(positions, False, [42] * 64)
        probe(positions, True, [1, WORKSPACE, WORKSPACE + 1, WORKSPACE + 2, 0, WORKSPACE, 0] + [WORKSPACE] * 57,
              ordered=True)

        # Eight records fill all 128 cells. The final origin is bit 63
        # of an origin word, independent of alias bits in a temporary span.
        row = "record Row<T>(a:T,b:T,c:T,d:T,e:T,f:T,g:T,h:T);"
        wide = ""
        local = [42] * 64
        pairs = []
        for start in range(0, 64, 8):
            values = ",".join(f"packed_slice({i},1)" for i in range(start, start + 8))
            wide += f"let r{start}=Row({values});"
            local[start] = 549536 + start * 2
            for i in range(start, start + 8):
                pairs.extend([1 << i, rows[i]])
        probe(row + main + wide + "}", False, [42] * 64)
        probe(row + main + wide + "}", True, local, fields=pairs, ordered=True)

        # Scalar fields also fill the entire table. A position has no
        # origins, even when the probe poisoned both words of its pair.
        numbers = "".join(f"let r{i}=Row(" + ",".join(map(str, range(i, i + 8))) + ");" for i in range(0, 64, 8))
        probe(row + main + numbers + "}", False, [42] * 64)
        probe(row + main + numbers + "}", True, local, fields=[word for i in range(64) for word in (0, i + 1)],
              ordered=True)

        # Two expired origins stay distinct. Field h shares g, exercising
        # temporary bit 63 and the highest two local bits at the same time.
        pad = "".join(f"let n{i}=0;" for i in range(56))
        group = "{let x=packed_slice(1,1);let y=packed_slice(2,1);Row(x,y,x,y,x,y,x,x)}"
        source = row + main + pad + f"let r=if true {group} else {group};}}"
        masks = [1, 2, 5, 10, 21, 42, 85, 213]
        grouped = []
        for mask in masks:
            grouped.extend([mask << 56, rows[1 if mask & 1 else 2]])
        probe(source, False, [42] * 56 + [0, 0] + [42] * 6)
        probe(source, True, [0] * 56 + [549648, rows[2]] + [42] * 6, fields=[42] * 112 + grouped, ordered=True)

        # With 508 groups the constructor runs in frame 511, its final
        # operand in 512. A separate nullary call can itself use frame 512.
        inputs = "".join(f"let s{i}=packed_slice({i},1);" for i in range(8))
        labels = ",".join(f"{key}:s{i}" for i, key in reversed(list(enumerate("abcdefgh"))))
        deep = inputs + "let value=" + "(" * 508 + f"Row({labels})" + ")" * 508 + ";"
        idle = "fn idle()->unit{}"
        # Omit stdout so a zero-length output summary cannot trigger ordering
        # and erase the marker just past the last caller row.
        source = row + idle + "fn main()->unit needs{native}{" + deep + "(" * 509 + "idle()" + ")" * 509 + "}"
        probe(source, False, [0] * 8 + [42] * 56)
        bound = pairs[:16]
        for i in range(8):
            bound[2 * i] |= 1 << (8 + i)
        probe(source, True, rows[:8] + [549552] + [42] * 55, fields=[42] * 16 + bound,
              last_call=[0] * 3, caller=pairs[:16], incoming=0)

        # Two array fields consume ten lanes but only two logical pairs.
        # Put the 16-word record in slots 48..63 and its eight pairs
        # in frame 511. The slice in physical word 15 uses logical field 7.
        board = ("record Board<T,U>(a:[option<T>;4],b:[u64;2],c:u64,d:u64,e:u64,f:u64,g:u64,h:U);"
                 "fn main()->unit needs{native}{let a=[some(1),none,some(3),none];let b=[10,11];"
                 "let s=packed_slice(31,1);" + "".join(f"let pad{i}=0;" for i in range(37)))
        construct = "Board(h:s,g:7,f:6,e:5,d:4,c:3,b:b,a:a)"
        grouped_board = "(" * 508 + construct + ")" * 508
        at_edge = "let r=" + grouped_board + ";}"
        args = [0, 0, 0, 0, 0, 4, 0, 5, 0, 6, 0, 7, 0, 8, 1 << 10, rows[31]]
        bound = args.copy()
        bound[14] |= 1 << 55
        probe(board + at_edge, False, [42] * 10 + [0] + [42] * 53)
        probe(board + at_edge, True, [42] * 10 + [rows[31]] + [0] * 37 + [549632] + [42] * 15,
              fields=[42] * 96 + bound, caller=args, incoming=0)

        # Also fill the same row with 16 store operands after ordering.
        # The final argument runs in the last frame and must leave its row clear.
        operands = range(1, 17)
        args = ",".join(map(str, operands))
        formals = ",".join(f"p{i}:u64" for i in range(16))
        writer = f"fn last({formals})->u64 needs{{native}}{{packed_set(p15,p0)}}"
        deep = "let x=" + "(" * 508 + f"last({args})" + ")" * 508 + ";"
        probe(writer + main + deep + "}", True, [0] * 16 + [42] * 48, caller=operands, ordered=True)

        # Run keeps the deferred input in word zero and its two service
        # operands in words one and two at the same maximum call depth.
        fire = "fn fire(i:u64,pad:u64,x:u64)->result needs{native}{ok(packed_set(i,x))}"
        pending = "let p=and_then(defer(fire,31),fire);"
        deep = pending + "let _discard_r=" + "(" * 508 + "run(p,29,1)" + ")" * 508 + ";"
        probe(fire + main + deep + "}", True, [0] * 3 + [42] * 61, caller=[31, 29, 1], ordered=True)

        # Packed roots are one-based. Slot 63 therefore occupies the
        # very top bit above the final exact span. The scalar index is
        # an operand, not an origin, even in a row containing both.
        last = "".join(f"let n{i}=0;" for i in range(62)) + "let a=packed_slice(31,1);let b=packed_slice(30,2);"
        paired = EDGE + "fn consume(r:result)->unit{match r{ok(n){}err(e){}}}" + main + last
        deep = "consume(" + "(" * 507 + "edge(a,b,0)" + ")" * 507 + ")"
        view = (30 << 32) | 2
        probe(paired + deep + "}", True, [0] * 62 + [rows[31], view],
              caller=[(63 << 57) | rows[31], (64 << 57) | view, 0], ordered=True)

        # Root, block, print, 507 eager calls, mover and its arguments
        # use 512 frames. Grouping parentheses would prevent staging.
        mover = f"fn mover({formals})->u64 needs{{native}}{{packed_copy(p15,p14,p13)}}"
        operands = [*range(1, 16), 64]

        def at_limit(dest, depth=507, prior=""):
            args = ",".join(map(str, [*operands[:-1], dest]))
            nested = "wrap_add(0," * depth + f"mover({args})" + ")" * depth
            return mover + main + full + prior + f"print({nested})}}"

        probe(at_limit(64), False, [0] * 64)
        for prior, staged in [("", copy_row(64, 15, 14)), ("print(packed_copy(80,9,2));", copy_row(80, 9, 2))]:
            probe(at_limit(64, prior=prior), True, rows, loans=rows, caller=operands, ordered=True, root=staged,
                  incoming=UNKNOWN_OUTPUT)

        # The eighth variant nested inside err uses all six tag bits.
        # Unpack into slots 61 and 63 with the highest valid byte start.
        tagged = (f"let r:result<u64,Event>=err(Event.H(packed_slice({WORKSPACE - 1},1)));"
                  "let absent:option<bytes>=none;let present=some(false);" +
                  "".join(f"let b{i}=true;" for i in range(54)) +
                  "match r{ok(n){} err(e){match e{Event.H(s){print(slice_len(s))} _{}}}}")
        end = ((WORKSPACE - 1) << 32) | 1
        probe(EVENT + main + tagged + "}", False, [42] * 63 + [0])
        probe(EVENT + main + tagged + "}", True,
              [34 * TAG | end, 42, 42, 2 * TAG, 42, TAG, 42] + [TAG] * 54 + [8 * TAG | end, 42, end],
              incoming=UNKNOWN_OUTPUT, ordered=True)

        # The last formal's relative span resolves to the last workspace
        # byte. Anonymous slots retain the wrapper's earlier formal facts.
        wrapped = (EVENT + wrapper("subslice(p15,1,1)") + main + "let e=wrap(" + "packed_slice(0,1)," * 15 +
                   f"packed_slice({WORKSPACE - 2},2));match e{{Event.H(s){{borrow v=s;")
        local = [i * PARAM for i in range(1, 17)] + [42] * 48
        local[0], local[2], local[3] = 8 * TAG | end, end, end
        probe(wrapped + "}_{}}}", True, local, loans=[end], ordered=True)

        # A failed guard preserves the original subject for the next
        # binding in slot 63. A successful one clears it before reuse.
        guard = (EVENT + main + "let e=Event.G(7);" + "".join(f"let n{i}=0;" for i in range(61)) +
                 "match e{Event.G(i) if ")
        for test, last_fact in [("i==8", 8), ("7==i", 0), ("false||i<7", 8), ("i>=7&&true", 0)]:
            source = guard + test + " {} Event.G(j){} _{}}}"
            probe(source, True, [7 * TAG | 8, 42] + [0] * 61 + [last_fact], ordered=True)

        # An option nested in ok also carries its tag through a result match.
        # A later err binding reuses the same slot and clears its fact.
        for payload, inner in [("some(42)", 1), ("none", 2)]:
            source = main + f"let r:result<option<u64>,u64>=ok({payload});match r{{"
            success = "ok(p){match p{some(n){print(n)}none{}}}"
            for arms, fact in [(success + "err(e){}", 0), ("err(e){}" + success, inner * TAG)]:
                probe(source + arms + "}}", True, [(4 * inner + 1) * TAG, 42, 42, fact, 42, 0] + [42] * 58,
                      incoming=UNKNOWN_OUTPUT, ordered=True)

        # The two-word option uses one logical field. Both views of s
        # outlive its slot and share a bit, with distinct exact spans.
        mixed = "record Mixed<T>(pad:option<u64>,left:T,right:T);"
        escaped = ("let pair=if true {let s=packed_slice(20,4);"
                   "Mixed(right:subslice(s,2,2),pad:some(42),left:subslice(s,0,2))}"
                   "else {Mixed(none,packed_slice(50,1),packed_slice(60,1))};"
                   "let copy=Mixed(left:packed_slice(10,1),..pair);"
                   "let picked=copy.right;borrow loan=picked;")
        left, right = (20 << 32) | 2, (22 << 32) | 2
        adjacent = mixed + main + escaped + "print(packed_set(24,1))}"
        probe(adjacent, False, [0] + [42] * 7 + [0, 0] + [42] * 54)
        conditional = mixed + main + escaped + "if true {print(packed_set(24,1))}}"
        for program in (conditional, adjacent):
            probe(program, True, [549536, 42, 42, 42, 549544, 42, 42, 42, right, right] + [42] * 54,
                  fields=[0, 0, 2, left, 6, right, 42, 42, 0, 0, 32, rows[10], 70, right],
                  loans=[right], ordered=True, incoming=UNKNOWN_OUTPUT,
                  recent=[byte_entry(24, 1)] if program == adjacent else [])

        # A sibling can write the retired inner span while the outer
        # loan remains live. Nested calls must preserve the first arm.
        siblings = ("borrow outer=packed_slice(80,1);"
                    "if true {borrow inner=packed_slice(16,1);} else {print(packed_set(16,1))};")

        def literal_write(start):
            return (siblings + f"let s=if true {{packed_slice({start},1)}} else "
                    f"{{subslice(packed_slice({start - 1},2),1,1)}};borrow v=s;"
                    'let _discard_n=bytes_to_cells("a\\n",0,3);')

        def nested(depth):
            # Root, block, call and argument consume four of the 512 frames.
            view = "(" * depth + "packed_slice(0,1)" + ")" * depth
            return f"borrow v={view};print(packed_set(0,1))"

        overlap = "write overlaps borrowed slice"
        path = d / "spans.oil"
        via_try = ("fn via_try()->result needs{native}{let r:result<slice,u64>=ok(packed_slice(7,1));"
                   "let v=try r;borrow a=v;ok(packed_set(7,1))}fn main()->unit{}")
        limit = "too many local slots (limit 64)"
        double = "record Double(a:[u64;8],b:[u64;8]);"
        options = "let items:[option<bool>;4]=[none,some(false),none,some(true)];"
        selected = ("record Pos(at:u64,len:u64);" + main +
                    "let a=Pos(9,1);let b=if false {a} else {Pos(at:7,..a)};"
                    "let i=b.at;borrow v=packed_slice(i,b.len);")
        cases = [
            (board + at_edge, None, None),
            (board + "let extra=0;" + at_edge, limit, limit),
            (board + "let r=(" + grouped_board + ");}", "nesting limit", "nesting limit"),
            (main + pad + options + "}", None, None),
            (main + pad + "let extra=0;" + options + "}", limit, limit),
            (wrapped + f"print(packed_set({WORKSPACE - 1},1))" + "}_{}}}", None, overlap),
            (wrapped + f"print(packed_set({WORKSPACE - 2},1))" + "}_{}}}", None, None),
            (paired + "consume(edge(a,b,0))}", None, None),
            (paired + "consume(edge(a,b,1))}", None, overlap),
            (paired + "consume(edge(b,b,0))}", None, "arguments alias during a borrow"),
            (selected + "print(packed_set(7,1))}", None, overlap),
            (selected + "print(packed_set(8,1))}", None, None),
            (fire + main + pending + "borrow v=packed_slice(31,1);let _discard_r=run(p,29,1);}", None, overlap),
            (fire + main + pending + "borrow v=packed_slice(29,1);let _discard_r=run(p,29,1);}", None, None),
            (adjacent, None, None),
            (at_limit(64), None, None),
            (at_limit(63), None, overlap),
            (at_limit(64, 508), "nesting limit", "nesting limit"),
            (mixed + main + escaped + "print(packed_set(23,1))}", None, overlap),
            (mixed + main + escaped + "let _discard_n=slice_put(pair.left,0,1);}",
             None, "cannot write to slice while borrowed"),
            (via_try, None, overlap),
            (row + main + "let extra=0;" + wide + "}", limit, limit),
            (row + main + inputs + "let r=Row(" + "s0," * 8 + "s7);}",
             "too many record fields", "too many record fields"),
        ]
        if c.deferred_arrays:
            # Four absent elements still consume eight words before a
            # later scalar supplies the type. A shorter literal must fail.
            deferred = ("record Pending<T>(items:[option<T>;4],words:[u64;7],key:T);" + main +
                        "let p=Pending([none,none,none,none],[1,2,3,4,5,6,7],8);"
                        "let q=Pending(items:[none,none,none,none],..p);}")
            mismatch = "record field type mismatch"
            cases.append((deferred, None, None))
            cases.append((deferred.replace("items:[none,", "items:["), mismatch, mismatch))
        for program, error in [
            ("record Extra(a:[u64;8],b:[u64;8],c:u64);", "too many record words"),
            (double + "fn f(x:Double,y:u64)->unit{}", "too many argument slots"),
            (double + "fn f(x:result<Double,u64>)->unit{}", "invalid result payload type"),
            (double + "fn f(x:result<u64,Double>)->unit{}", "invalid result payload type"),
        ]:
            cases.append((program + "fn main()->unit{}", error, error))
        for test, error in [("i==7", None), ("i==8", overlap)]:
            program = (EVENT + main + "let e=Event.G(7);borrow v=packed_slice(7,1);match e{Event.G(i) if " +
                       test + " || packed_set(i,1)==0 {} _{}}}")
            cases.append((program, None, error))
        for body, strict in [
            ("let at=if false {7} else {0};let copy=at;borrow v=packed_slice(0,1);print(packed_set(copy,1))", overlap),
            ("let at=if true {7} else {0};let copy=at;borrow v=packed_slice(0,1);print(packed_set(copy,1))", None),
            (full + "print(packed_set(64,1))", None),
            (full + "print(packed_set(63,1))", overlap),
            (full + "borrow extra=packed_slice(64,1);", limit),
            (nested(508), overlap),
            (nested(509), "nesting limit"),
            (siblings + "print(packed_set(80,1))", overlap),
            # The escaped literal writes two cells, despite capacity three.
            (literal_write(8), overlap),
            (literal_write(16), None),
        ]:
            cases.append((main + body + "}", None if strict == overlap else strict, strict))
        for program, ordinary, strict in cases:
            path.write_text(program)
            for flags, error in [((), ordinary), (("--strict-borrows",), strict)]:
                for compiler in ("stage", "darwin"):
                    with self.subTest(compiler=compiler, flags=flags, body=program[-80:], expected=error):
                        proc = run(d / compiler, "check", "--json", "--must-use", *flags, path,
                                   status=2 if error else 0)
                        issues = json.loads(proc.stdout)["diagnostics"]
                        self.assertEqual([issue["message"] for issue in issues], [error] if error else [])

        print("Verified 64 loans and field pairs, enum guards and returned spans, 512 frames, try and decoded lengths")

    def check_wide(self, d, run):
        # Observe all 16 lanes and both 15-word payloads. A live addend
        # across the 17-word calls checks the caller's stack adjustment.
        expected = [(1 << 64) - 1, *range(1, 15), 99,
                    0, "-", 1 << 63, 4, *range(21, 28), 101,
                    "-", "F", "T", "-", *range(31, 38), 102]
        source = HERE / "wide.oil"
        for mode, flags in [("ordinary", ("--must-use",)), ("strict", ("--must-use", "--strict-borrows")),
                            ("checked", ("--checked",))]:
            app = d / f"wide-{mode}"
            run(d / "stage", "check", "--json", *flags, source)
            run(d / "stage", "build", *flags, source, "-o", app)
            result = run(app)
            self.assertEqual(result.stdout, "".join(f"{word}\n" for word in expected).encode(), mode)
            self.assertEqual(result.stderr, b"", mode)
        print("Verified 16 product lanes, 17-word calls and both result arms through local slot 63")

    def test_measured_sizes(self):
        host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
        guest, key = ("arm64", "QEMU_AARCH64") if host == "x64" else ("x64", "QEMU_X86_64")
        self.measure(host, [])
        if os.environ.get(key):
            self.measure(guest, [os.environ[key]])

    def measure(self, host, runner):
        print(f"Testing linux-{host} compiler host" + (" under QEMU" if runner else ""))
        c = Compiler(ROOT)
        layouts = check()
        tables = {m.target: m.regions for m in layouts}
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            stage = d / "stage"

            def run(*args, source=b"", status=0):
                process = subprocess.run([*runner, *args], cwd=ROOT, input=source, capture_output=True, timeout=60)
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
            self.check_capture(d, run)
            self.check_areas(c, d, run)
            self.check_spans(c, d, run)
            self.check_summaries(c, d, run)
            self.check_wide(d, run)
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
