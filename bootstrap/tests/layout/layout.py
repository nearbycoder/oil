"""Source anchors and byte ranges shared by the compiler layout checks."""
from dataclasses import dataclass
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
CELL = 8
WORKSPACE = 4_194_304 * CELL
COMPILE = "order emit"
FRONTEND = "load order emit"
QUOTED = r'"(?:\\.|[^"\\])*"'


class LayoutError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise LayoutError(message)


class Source:
    """Match reviewed expressions inside one declaration, ignoring comments and trivia."""

    def __init__(self, root, path):
        self.path = path
        self.raw = (root / path).read_text(encoding="utf-8")
        self.clean = re.sub(QUOTED + r'|//[^\n]*',
                            lambda m: m[0] if m[0].startswith('"') else '', self.raw)
        self.code = re.sub(QUOTED, '""', self.clean)
        self.functions = {}
        parts = re.split(r"(?m)^fn\s+(\w+)\s*\(", self.code)
        for name, body in zip(parts[1::2], parts[2::2]):
            require(name not in self.functions, f"{path}: duplicate fn {name}")
            self.functions[name] = "".join(body.split())

    def body(self, fn):
        require(fn in self.functions, f"{self.path}: missing fn {fn}")
        return self.functions[fn]

    def expect(self, fn, *expressions):
        """Check a single expression or a sequence in execution order."""
        body = self.body(fn)
        for expr in expressions:
            _, match, body = body.partition("".join(expr.split()))
            require(match, f"{self.path} {fn}: expected {expr}")

    def number(self, fn, expr):
        pattern = re.escape("".join(expr.split())).replace(r"\#", r"(\d+)(?!\d)")
        matches = re.findall(pattern, self.body(fn))
        require(len(matches) == 1, f"{self.path} {fn}: expected one {expr}")
        return int(matches[0])

    def constant(self, name, suffix=""):
        pattern = rf"\bconst\s+{name}\s*:\s*u64\s*=\s*(\d+){suffix}\s*;"
        matches = re.findall(pattern, self.code)
        require(len(matches) == 1, f"{self.path}: missing or ambiguous const {name}")
        return int(matches[0])

    def templates(self):
        # Include the string arguments of helpers such as builtin and ins.
        # A conservative maximum over hex strings, independent of call count.
        strings = re.findall(QUOTED, self.clean)
        return max((len(s) - 2 for s in strings if re.fullmatch('"[0-9a-f]+"', s)), default=0)


@dataclass(frozen=True)
class Region:
    name: str
    start: int
    end: int
    phases: frozenset

    def __str__(self):
        return f"{self.name} [{self.start}, {self.end})"


class Layout:
    def __init__(self, target):
        self.target = target
        self.regions = {}
        self.mapped = FRONTEND
        if target == "linux":
            self.mapped += " map"
        if target == "macos-arm64":
            self.mapped += " save map"

    def packed(self, name, start, size, phases=COMPILE):
        area = Region(name, start, start + size, frozenset(phases.split()))
        require(name not in self.regions and area.phases, f"invalid region {name}")
        require(size > 0 and 0 <= start < area.end <= WORKSPACE,
                f"{self.target}: {area} outside {WORKSPACE}-byte workspace")
        for other in self.regions.values():
            live = other.phases & area.phases
            if live and start < other.end and other.start < area.end:
                raise LayoutError(f"{self.target} {','.join(sorted(live))}: {area} overlaps {other}")
        self.regions[name] = area
        return area

    def cells(self, name, start, count=1, phases=COMPILE):
        return self.packed(name, start * CELL, count * CELL, phases)


class Compiler:
    """Read shared dimensions from live allocation code and cross-check consumers."""

    def __init__(self, root):
        s = self.source = Source(root, "oil.oil")
        self.deferred_arrays = "array_parameter(ty)" in s.body("prefix")
        self.maps = Source(root, "targets/macos/maps.oil")
        s.expect("scalar_call", f"f(5) >= {WORKSPACE // CELL}")
        s.expect("packed_call", f"f(5) > {WORKSPACE - CELL}", f"f(5) >= {WORKSPACE}")
        for addr in re.findall(r"\b(?:cell|put_cell|set|inc|dec|getn|put)\(\s*(\d+)\b", s.code):
            require(int(addr) < WORKSPACE // CELL, f"oil.oil: cell {addr} outside workspace")
            require(int(addr) != 117 and not 128 <= int(addr) < 530000,
                    f"oil.oil: direct cell {addr} aliases adapter or packed text")
        self.text = s.number("read_input", "let p = add(#, i)")
        self.limit = s.number("read_input", "let limit = #;")
        s.expect("read_input", f"packed_set(add({self.text - 1}, start), 0)",
                 "sub(add(limit, 1), i)", "packed_read(p, count)")
        s.expect("lex", f"lex_span({self.text}, add({self.text - 1}, cell(3)))")
        self.names = s.number("builtin_type", "let p = add(#, cell(12))")
        s.expect("builtin_type", f"add(p, len(name)) <= {self.text},")
        self.tokens = s.number("tok", "if next > # {")
        self.token_base = s.number("token", "wrap_add(#, i)")
        for fn, index in [("tok", "next"), ("pos", "i"), ("kind", "i"), ("size", "i"),
                          ("number", "t"), ("typename", "t"), ("prefix", "t"), ("call_dependency", "t")]:
            s.expect(fn, f"wrap_add({self.token_base}, {index})")
        s.expect("statements", "token(add(cell(4), cell(123)))",
                 f"last < token({self.tokens})", "inc(123)", "set(token(add(cell(4), cell(123)))")
        self.functions = s.number("register", "must(cell(6) < #,")
        s.expect("header", f"must(cell(6) < {self.functions},")
        s.expect("discover_header", f"if cell(6) >= {self.functions} {{")
        self.fn_base = s.number("fnbase", "wrap_add(#, wrap_mul(id, 7))")
        self.root = s.number("header", "let root = #;")
        self.origins = s.number("argument_origins", f"add(#, sub(cell(8), {self.root}))")
        self.image = s.number("emit", "packed_set(wrap_add(#, p),")
        self.image_size = s.number("emit", "if p >= # {")
        s.expect("code", f"if end > {self.image_size} {{", f"wrap_add({self.image}, begin)")
        s.expect("half", f"if p > {self.image_size - 2} {{", f"wrap_add({self.image}, p)",
                 f"wrap_add({self.image + 1}, p)")
        s.expect("word", f"if p > {self.image_size - 4} {{")
        s.expect("image_word", f"wrap_add({self.image}, p)")
        s.expect("main", f"write_span({self.image}, pc())")
        self.scratch = s.number("code", "let j = wrap_add(#, wrap_mul(i, 2))")
        decoder = f"bytes_to_cells(s, {self.scratch}, if cell(1718784) != 0"
        self.strict_capacity = s.number("code", decoder + " { # } else")
        self.capacity = s.number("code", decoder + f" {{ {self.strict_capacity} }} else {{ # }})")
        self.builtins = re.findall(r'\b(?:inline_)?builtin\(\s*"([a-zA-Z0-9_]+)"', s.clean)
        require(len(self.builtins) == len(re.findall(r'\b(?:inline_)?builtin\(\s*"', s.clean)),
                "review non-identifier builtin name")
        require(sum(map(len, self.builtins)) <= self.text - self.names, "builtin names exceed packed area")
        require(self.functions > len(self.builtins) and self.tokens > len(self.builtins),
                "builtin table exceeds function or token capacity")
        self.template_size = s.templates()
        for mode, capacity in [("ordinary", self.capacity), ("strict", self.strict_capacity)]:
            require(0 < self.template_size <= capacity,
                    f"largest hex template ({self.template_size} cells) exceeds {mode} decoder capacity {capacity}")

    def tables(self, m, *, single=False, token_limit=None):
        s = self.source
        signing = " copy sign" if m.target.startswith("macos-") else ""
        render = " render" if token_limit else ""
        m.cells("header", 0, 117, m.mapped + signing + render)
        if single:
            m.cells("adapter state", 117, 1, FRONTEND)
        m.cells("constants and flags", 118, 6, m.mapped + signing)
        m.cells("callback state", 124, 4, FRONTEND)
        m.packed("builtin names", self.names, self.text - self.names, FRONTEND)
        records = s.number("nominal_declaration", "require(cell(97) < #,")
        fields = s.number("record_declaration", "require(n < #,")
        s.expect("enum_declaration", f"require(n < {fields},")
        s.expect("field_slot", "add(add(d, 2), mul(i, 4))")
        stride = 2 + 4 * fields
        base = s.number("record_slot", f"add(#, mul(i, {stride}))")
        m.cells("nominal descriptors", base, records * stride)
        s.expect("is_record", f"d >= {base} && d < {base + records * stride}")
        parameters = s.number("parameter_digit", "must(cell(98) < #,")
        s.expect("parameter_digit", "inc(98)", "put(539000, cell(98), t)")
        m.cells("indexed parameters", 539001, parameters)
        s.expect("nominal_declaration", "put(548000, cell(97),")
        s.expect("record_declaration", "put(548256, sub(cell(97), 1),")
        s.expect("record_words", f"wrap_add(548000, wrap_sub(d, {base}) / {stride})) / 16")
        s.expect("enum_instance", f"require(cell(97) < {records},", "let instance = record_slot(cell(97))",
                 "put(instance, 4, d)", "put(instance, 5, types)", "put(548000, cell(97), width)",
                 "put(548256, cell(97), 0)", "inc(97)")
        m.cells("nominal widths", 548000, records)
        m.cells("type parameter counts", 548256, records)
        s.expect("bind", "let index = cell(7)", "let q = variable(index)")
        slots = s.number("bind", "if add(index, type_width(t)) > # {")
        require(slots <= 64, "local origin mask exceeds one word")
        self.scope_tables(m, slots)
        require(fields * 2 <= 16, "field pairs exceed a caller's argument row")
        s.expect("field_bounds", f"wrap_add(548512, wrap_add(wrap_mul(index, {fields * 2}), wrap_mul(i, 2)))")
        m.cells("field bounds", 548512, slots * fields * 2)
        pairs = s.number("bind_fields", "let dest = add(#, mul(slot, 2))")
        m.cells("field loan pairs", pairs, slots * 2)
        m.cells("tokens and trailing map rows", self.token_base + 1, token_limit or self.tokens, m.mapped + render)
        m.cells("functions", self.fn_base, self.functions * 7,
                m.mapped + (signing if m.target == "macos-arm64" else ""))
        s.expect("failed_bucket", "add(1714688, sub(name_bucket(name), 4180000) / 2)")
        m.cells("failed names", 1714688, 4096)
        s.expect("header", "set(1718785, 0)", "set(1718786, 0)", "set(1718787, 0)")
        m.cells("borrow state", 1718784, 4)
        m.cells("first loan summary descriptor", 1718788)
        s.expect("integer_literal", "put_cell(1718790, t)", "put_cell(1718791, value)")
        m.cells("last integer", 1718790, 2)
        s.expect("project_field", "set(1718792, local_bounds)")
        s.expect("comparison_guard", "cell(1718792)")
        m.cells("direct field bounds", 1718792, 1)
        s.expect("read_name", "put_cell(1718793, cell(8))")
        m.cells("last local read frame", 1718793, 1)
        s.expect("paths", "set(1718801, yes)", "set(1718802, no)")
        m.cells("must-use state", 1718800, 4)
        s.expect("driver_options", "set(1718804, first)", "set(1718805, argc())")
        s.expect("driver_option", "set(1718806, cell(1718804))")
        m.cells("driver options", 1718804, 3, FRONTEND)
        s.expect("result_type", "set(1718807, 0)")
        s.expect("remember_outcome", "put(1719528, slot, cell(1718807))")
        m.cells("known enum tag", 1718807)
        s.expect("header", "set(1718811, 0)")
        m.cells("result summary and active folds", 1718808, 4)
        s.expect("header", "set(1718812, 0)")
        m.cells("capture header", 1718812)
        s.expect("guard_paths", "add(1718820, sub(entry, 1720448))")
        m.cells("guard paths", 1718820, slots * fields)
        s.expect("result_bit", "getn(1719332, slot)")
        m.cells("slot bits", 1719332, slots)
        s.expect("constant_declaration", "put(1719400, token_byte(name, 0), 1)")
        m.cells("ASCII constant initials", 1719400, 128)
        s.expect("bind", "put(1719528, index, 0)")
        m.cells("local outcomes", 1719528, slots)
        s.expect("order_functions", "cell(1719601)", "cell(1719603)", "set(1719602, cell(94))")
        m.cells("reachability", 1719601, 3)
        for name, address in (("true exclusions", 1719616), ("false exclusions", 1719680)):
            s.expect("conditional_bool", f"put({address}, slot,")
            s.expect("read_outcome", f"getn({address}, slot)")
            m.cells(name, address, slots)
        self.span_tables(m, slots)
        checked = s.number("driver_options", "if cell(#) != 0 { set(1718784, 1)")
        m.cells("checked profile", checked)
        m.cells("nested view cursors", 1718798, 2)
        s.expect("driver_option", f'inc({checked}); true }} else {{ if equal(flag, "") {{ inc(1718784)')
        s.expect("driver_options", f"require(cell({checked}) <= 1,", f"if cell({checked}) != 0 {{"
                 "set(1718784, 1); if !must_use() { set(1718800, 1) }")
        self.option_arrays()
        self.array_records()
        s.expect("variable", "wrap_add(1720000, wrap_mul(i, 7))")
        m.cells("locals", 1720000, slots * 7)
        s.expect("variant_branches", f"add(1720448, mul(slot, {fields}))")
        m.cells("enum branches", 1720448, slots * fields)
        last = s.number("enter", "if parent >= # {")
        s.expect("f", "cell(wrap_add(cell(8), k))")
        s.expect("save", "put_cell(wrap_add(cell(8), k), x)")
        s.expect("enter", "let parent = cell(8)", f"if parent >= {last} {{ stop(",
                 "let p = wrap_add(parent, 16)", "put_cell(8, p)")
        require((last - self.root) % 16 == 0, "unaligned final parser frame")
        frames = (last - self.root) // 16 + 1
        m.cells("parser frames", self.root, frames * 16)
        plans = s.number("plan", "n < 32 && cell(22) < #,")
        s.expect("plan", "add(1730000, mul(cell(22), 68))", "put(base, 67,")
        m.cells("effect plans", 1730000, plans * 68)
        self.alias_tables(m, slots)
        self.region_tables(m, slots)
        s.expect("is_plan", f"t >= 1730000 && t < {1730000 + plans * 68}")
        index = f"sub(cell(8), {self.root}) / 16"
        calls = s.number("call_loans", f"add(#, mul({index}, 3))")
        m.cells("call loans", calls, frames * 3)
        arm = s.number("arm_path", f"add(#, {index})")
        m.cells("arm paths", arm, frames)
        s.expect("argument", f"put(arm_path(), {frames}, cell(1718802))")
        s.expect("invoke_paths", f"argument_paths(getn(p, {frames}))")
        m.cells("second argument paths", arm + frames, frames)
        s.expect("parameter_digit", "add(4097152, cell(6))")
        s.expect("record_bounds", "add(4097152, cell(6))")
        m.cells("range signatures", 4097152, self.functions)
        pairs = s.number("record_bounds", "must(cell(72) < #,")
        m.cells("range pairs", s.number("range_pair", "add(#, mul(sub(i, 1), 2))"), pairs * 2)
        s.expect("visit_functions", "wrap_add(4160000, cell(94))")
        s.expect("attempt_body", "add(4160000, index)")
        m.cells("body order and consumed failure links", 4160000, self.functions)
        depth = s.number("constant_push", "must(cell(120) < #,")
        stack = s.number("constant_push", "add(#, mul(cell(120), 3))")
        s.expect("constant_expression", f"add({stack - 3}, mul(cell(120), 3))")
        m.cells("constant stack", stack, depth * 3)
        s.expect("name_bucket", "wrap_add(4180000, wrap_mul(hash & 4095, 2))")
        m.cells("name buckets", 4180000, 4096 * 2, FRONTEND)
        s.expect("constant_bucket", "add(4188192, name_bucket(name) & 1023)")
        m.cells("constant buckets", 4188192, 1024)
        count = s.number("constant_declaration", "require(cell(119) < #,")
        m.cells("constant rows", s.number("constant_declaration", "add(#, mul(cell(119), 2))"), count * 2)
        self.scratch_tables(m, single, frames)

    def scope_tables(self, m, slots):
        s = self.source
        # A cleanup with zero arguments occupies a row, but no locals.
        s.expect("header", "set(547200, 0)", "set(547201, 0)")
        s.expect("cleanup_row", "add(547202, mul(i, 9))")
        s.expect("register_cleanup", "require(cell(547200) < 64,", "let row = cleanup_row(cell(547200))",
                 "let slot = cell(7)", f"require(add(slot, words) <= {slots},", "put(row, 8,",
                 "put(547778, add(slot, i),", "put(547842, add(slot, i),", "reserve_slots(words)", "inc(547200)")
        s.expect("replay_cleanup", "getn(547778, add(slot, i))", "getn(547842, add(slot, i))")
        m.cells("cleanup state", 547200, 2)
        m.cells("cleanup rows", 547202, 9 * 64)
        m.cells("cleanup origins", 547778, slots)
        m.cells("cleanup keys", 547842, slots)
        # The lexer's cursor is incremented before writing the first frame.
        s.expect("lex_span", "set(4193600, 4193600)", "require(cell(4193600) < 4194112,",
                 "inc(4193600)", "lex_text(p, end)", "let top = cell(4193600)")
        s.expect("lex_text", "dec(4193600)", "set(cell(4193600), mul(start, 4294967296) | 1)")
        m.cells("interpolation stack", 4193600, 1 + 512, FRONTEND)

    def alias_tables(self, m, slots):
        s = self.source
        local = s.number("bind", "if cell(1718784) != 0 { put(#, index, 0) }")
        current = s.number("alias_value", "let ref = cell(#)")
        saved, tentative = current + 1, current + 2
        first = s.number("header", f"set({saved}, #)")
        end = s.number("alias_reserve", "if add(p, n) > #")
        m.cells("symbolic locals", local, slots)
        m.cells("alias state", current, 3)
        m.cells("alias expressions", first, end - first)
        s.expect("header", f"if cell(1718788) == 0 {{ set({saved}, {first}) }};"
                 f"set({tentative}, cell({saved})); set({current}, 0);"
                 f"for i in range(n) {{ put({local}, i, mul(add(i, 1), 4294967296)) }}")
        s.expect("unbounded_type", f"if cell(1718784) != 0 {{ set({current}, 0) }}")
        s.expect("read_name", f"set({current}, getn({local}, sub(v, variable(0)) / 7))")
        s.expect("statements", f"if cell(1718784) != 0 && f(6) == 0 {{ put({local}, slot, cell({current})) }}")
        s.expect("variant_arm", f"put({local}, slot, payload)")
        s.expect("alias_reserve", f"let p = cell({tentative}); if add(p, n) > {end} {{ 0 }} else {{"
                 f"set({tentative}, add(p, n)); p }}")
        s.expect("alias_formal", f"x != 0 && x <= {16 << 32} && (x & 4294967295) == 0")
        s.expect("alias_pointer", f"let p = sub(x / 4294967296, {1 << 29})",
                 f"if (x & 4294967295) == {1 << 31} && p >= {first} && p <= {end - 5} {{ p }} else {{ 0 }}")
        s.expect("alias_node", "let p = alias_reserve(5); if p == 0 { 0 } else {"
                 "set(p, op); put(p, 1, ref); put(p, 2, a); put(p, 3, b); put(p, 4, window);"
                 f"mul(add(p, {1 << 29}), 4294967296) | {1 << 31}")
        s.expect("alias_argument", "let dest = add(argument_origins(), n)", "let count = getn(record_base(t), 1)",
                 "alias_reserve(count)", "if row != 0 { for i in range(count) { put(row, i, field_span(field_value(i))) }")
        s.expect("resolve_alias", "let op = cell(p); let ref = getn(p, 1)",
                 "let input = getn(args, sub(ref / 4294967296, 1))",
                 "let a = getn(p, 2); let b = getn(p, 3); let window = getn(p, 4)",
                 f"if input < {first} || input >= {end} {{ unknown }} else {{ let fact = getn(input, a)")
        s.expect("finish_body", "if cell(1718784) != 0 && ret == 6 && cell(9) == ret && (f(9) | f(10) | f(11)) == 0 {"
                 "let view = alias_value(6); if view != 0 { save(9, 132); save(10, view) }",
                 "request_order()", "for i in range(3) { put(pairs, i, f(add(9, i))) }",
                 "if kind == 6 || ((kind == 132 || (kind >= 1 && kind <= 4)) &&"
                 f"(alias_pointer(f(10)) != 0 || alias_pointer(f(11)) != 0)) {{ set({saved}, cell({tentative})) }}")
        s.expect("argument", "if (tag >= 1 && tag <= 4) || tag == 6 || tag == 132 || double_store(row)"
                 "{ alias_argument(n, t) }")
        s.expect("emit_known", "if ret == 6 && cell(1718788) != 0 && d >= cell(1718788) && cell(loan_pairs(d)) == 132",
                 "let view = getn(loan_pairs(d), 1); let p = alias_pointer(view)",
                 "alias_result(6, if p == 0 { alias_view(argument_origins(), view) } else { resolve_alias(argument_origins(), p) })")

        # Slot zero holds a formal loop count for stdout, even in a fold.
        s.expect("loops", "set(argument_origins(), if param { add(sub(v, variable(0)) / 7, 1) } else { 0 })",
                 "repeat_capture()", "alias_result(1, fold_address(index))")
        s.expect("loop_start", "put(argument_origins(), 1, alias_value(1)); put(argument_origins(), 2, add(cursor(), 1))")
        s.expect("fold_address", "let first = getn(argument_origins(), 2); let base = getn(argument_origins(), 1)",
                 "let n = f(9)", "n == cell(call_loans())", f"span_fits(base & 4294967295, mul(n, delta), {WORKSPACE - 1})")

    def region_tables(self, m, slots):
        s = self.source
        state = s.number("declarations", "if user { set(#, 0)")
        saved, tentative, first, last, key, conflict, scan = range(state + 1, state + 8)
        keys = s.number("bind", f"if cell({state}) != 0 {{ put(#, index, 0) }}")
        args = s.number("region_arguments", "add(#, offset)")
        size = s.number("region_arguments", "if offset < #")
        entries = s.number("region_contract", f"set({saved}, #)")
        end = s.number("region_publish", "if end <= #")
        m.cells("region state", state, 8)
        m.cells("region keys", keys, slots)
        m.cells("region call arguments", args, size)
        m.cells("region entries", entries, end - entries)
        require(size % 16 == 0 and (end - entries) % 3 == 0, "partial region argument row or entry")
        s.expect("declarations", f"if user {{ set({state}, 0); if cell(1718784) != 0 {{ region_contract() }} }}")
        s.expect("region_contract", f"region_library(name) {{ set({state}, name); set({saved}, {entries})")
        s.expect("header", f"if cell({state}) != 0 {{ set({tentative}, add(cell({saved}), 3)); set({last}, 0)",
                 f"for i in range(n)", f"if ty == 1 || ty == 5 {{ put({keys}, i, mul(add(i, 1), 4294967296)) }}")
        s.expect("region_mark", f"set({first}, first); set({last}, cursor()); set({key}, key)")
        s.expect("region_expression", f"if first == cell({first}) && cursor() == cell({last}) {{ cell({key}) }} else {{ 0 }}")
        s.expect("read_name", f"region_mark(t, getn({keys}, sub(v, variable(0)) / 7))")
        s.expect("statements", f"put({keys}, slot, region_expression(f(14)))")
        s.expect("region_arguments", f"let offset = sub(cell(8), {self.root});"
                 f"if offset < {size} {{ add({args}, offset) }} else {{ 0 }}")
        s.expect("region_argument", "if args == 0 { 18446744073709551615 } else { getn(args, i) }")
        s.expect("argument", f"if cell({state}) != 0 && f(14) >= fnbase(cell(29)) && region_arguments() != 0",
                 "put(region_arguments(), n, if wide { 33554434 } else { if key != 0 { key } else { store_operand(t) } })")
        s.expect("effects_step", f"if cell({state}) != 0 && region_arguments() != 0", "put(region_arguments(), f(4),",
                 "if region_arguments() != 0 { set(region_arguments(), input) }")
        s.expect("region_effect", f"let p = cell({tentative}); if add(p, 3) <= {end} {{"
                 f"set(p, key); put(p, 1, at); put(p, 2, n); set({tentative}, add(p, 3)) }} else {{ uncertain_write() }}",
                 f"set({conflict}, 1)", f"cell({conflict}) == 0", f"set({conflict}, 2)")
        s.expect("region_call", f"set({conflict}, 0)", f"set({scan}, {entries})",
                 f"while cell({scan}) < cell({saved}) && cell(cell({scan})) != d {{ set({scan}, getn(cell({scan}), 1)) }}",
                 f"let p = cell({scan}); if p == cell({saved}) {{ 0 }} else {{ let first = add(p, 3)",
                 "for i in range(sub(getn(p, 1), first) / 3) { let q = add(first, mul(i, 3))",
                 "region_substitute(args, cell(q))", "region_scalar(args, getn(q, 1)), region_scalar(args, getn(q, 2))",
                 "region_substitute(args, getn(p, 2))")
        s.expect("finish_body", "request_order()", "epilogue()", f"if cell({state}) != 0 {{ region_publish(ret) }}", "register(")
        s.expect("region_publish", f"let p = cell({saved}); let end = cell({tentative})",
                 f"if end <= {end} && (key != 0 || end > add(p, 3)) {{ set(p, fnbase(cell(6)));"
                 f"put(p, 1, end); put(p, 2, key); set({saved}, end) }}")

    def option_arrays(self):
        s = self.source
        # IDs 29..40 are three groups of four lengths. Each element
        # consumes a tag and a payload, even when the value is absent.
        s.expect("is_fixed_array", "t >= 21 && t <= 28")
        s.expect("is_option_array", "t >= 29 && t <= 40")
        s.expect("is_array_value", "is_fixed_array(t) || is_option_array(t)")
        s.expect("is_product", "is_option(t) || is_array_value(t) || is_record(t)")
        s.expect("fixed_type", "if item == 1 { add(20, n) } else { add(add(28, mul(sub(item, 17), 4)), n) }")
        s.expect("fixed_length", "if t <= 28 { sub(t, 20) } else { add(1, sub(t, 29) % 4) }")
        s.expect("fixed_item", "if t <= 28 { 1 } else { add(17, sub(t, 29) / 4) }")
        s.expect("fixed_annotation", "require(n >= 1 && n <= 8,", "require(n >= 1 && n <= 4,", "fixed_type(item, n)")
        s.expect("value_width", "if is_option_array(t) { mul(2, fixed_length(t)) }",
                 "if is_fixed_array(t) { sub(t, 20) } else { if is_option(t) { 2 }")
        # With deferred inference an all-none literal carries the generic
        # field ID until a sibling or update base establishes its payload.
        # Its observed length still determines the exact number of pops.
        if self.deferred_arrays:
            s.expect("prefix", "expr(1, if array_parameter(ty) { 16 } else { if is_option_array(ty) { fixed_item(ty) }")
            s.expect("fixed_element", "if item != 1 { stack_field(1, true) }", "let ty = if item == 16 {"
                     "add(sub(f(15), sub(f(15), 46) % 4), sub(n, 1)) } else { fixed_type(item, n) }",
                     "pop_fields(field_words(ty))", "if item != 1 { must(n < 4,", "else { must(n < 8,")
            s.expect("constructor_argument", "let actual = cell(9)",
                     "!(is_option_array(actual) || array_parameter(actual)) || field_words(field) != field_words(actual)")
        else:
            s.expect("fixed_element", "if is_option(item) { stack_field(1, true) }",
                     "pop_fields(value_width(ty))", "if is_option(item) { must(n < 4,", "else { must(n < 8,")
            s.expect("constructor_argument", "!is_option_array(cell(9)) || field_words(field) != value_width(cell(9))")
        s.expect("array_register", "let n = fixed_length(cell(9))", "require(i < n,",
                 "mul(sub(sub(n, 1), i), value_width(fixed_item(cell(9))))")
        s.expect("fixed_operation", "let n = value_width(ty)", "require(s != 63 || n <= 7,",
                 "let end = add(dest, value_width(item))", "if src < dest || src >= end { stack_field(src, true) }",
                 "if item == 1 && cell(48) == f(6)", "for i in range(n) { stack_field(i, true) }",
                 "save(4, fixed_length(ty)); save(5, ty)", "let ty = f(5)", "let end = add(dest, value_width(item))",
                 "for i in range(value_width(ty)) { if i < dest || i >= end { stack_field(i, false) } }")
        s.expect("checked_element", "let n = fixed_length(ty)", "pop_updated(value_width(ty))",
                 "discard(value_width(ty))")

    def array_records(self):
        s = self.source
        # Four lengths for each of four generic option-array parameters.
        # A field still has one descriptor even if it contributes eight lanes.
        s.expect("array_parameter", "t >= 46 && t <= 61")
        s.expect("field_parameter", "if array_parameter(t) { add(10, sub(t, 46) / 4) }",
                 "if t >= 42 && t <= 45 { sub(t, 32) }")
        s.expect("fixed_annotation", "if type_variable(item) { add(add(45, mul(sub(item, 10), 4)), n) }")
        s.expect("field_words", "if t < 17 { 1 }", "if t < 42 { value_width(t) }",
                 "if array_parameter(t) { mul(2, add(1, sub(t, 46) % 4)) } else { 2 }")
        arg = "payload" if s.body("specialize_field").startswith("field:u64,payload:u64)") else "arg"
        unbound = "field" if self.deferred_arrays else "0"
        s.expect("specialize_field", "if array_parameter(field)", f"if {arg} == 0 {{ {unbound} }} else {{"
                 f"fixed_type(add(16, {arg}), add(1, sub(field, 46) % 4))")
        s.expect("array_record", "let d = record_base(t)", "is_record(t) && !is_enum(t)", "range(getn(d, 1))",
                 "is_array_value(field) || array_parameter(field)")
        s.expect("record_declaration", "fixed_annotation(true)",
                 "let packed = wrap_add(cell(layout), mul(16, field_words(t)))",
                 "require(packed <= 256,", "put_cell(layout, packed)", "put(d, 1, add(n, 1))",
                 "if cell(layout) > 128 && !array_record(d)", "add(total, field_words(getn(p, 1)))",
                 "require(count <= 8,")
        s.expect("value_width", "if is_record(t)", "let d = record_base(t)",
                 "let width = getn(548000, sub(d, 530000) / 34)", "if width < 16 { width } else { width / 16 }")

        # Two 9-bit nominal IDs and two 16-bit substitution lists.
        # The wider arm determines the payload, and the tag needs one lane.
        s.expect("is_result", f"t >= {1 << 53} && t < {1 << 54}")
        s.expect("payload_id", "add(256, sub(record_base(t), 530000) / 34)")
        s.expect("result_pair", "add(mul(payload_id(success), 512), payload_id(error))",
                 f"if success < {1 << 21} && error < {1 << 21} {{ pair }}",
                 f"{1 << 53} | pair | (success ^ record_base(success)) | mul(error ^ record_base(error), 65536)")
        s.expect("payload_type", "if success { (t / 512) & 511 } else { t & 511 }",
                 f"if success {{ t / {1 << 21} }} else {{ t / {1 << 37} }}",
                 "record_instance(record_slot(sub(id, 256)), args & 65535)")
        s.expect("payload_annotation", "is_array_value(t) || is_option(t)",
                 "value_width(t) <= 7 || (array_record(t) && value_width(t) <= 15)")
        s.expect("type_width", "let a = value_width(payload_type(t, true))",
                 "let b = value_width(payload_type(t, false))", "add(1, if a > b { a } else { b })",
                 "else { value_width(t) }")
        s.expect("shift_payload", "let n = value_width(t)", "for i in range(sub(n, 1))",
                 "let dest = sub(n, i); move_field(sub(dest, 1), dest)", "move_field(add(i, 2), add(i, 1))")
        s.expect("field_register", "let after = sub(last, i)", "if record_words(d) == count { after }",
                 "fold j in range(after) with index = 0", "add(index, field_words(getn(field_slot(d, sub(last, j)), 1)))")
        s.expect("constructor_argument", "if field >= 17 { push_fields(field_words(field)) }")
        s.expect("labeled_fields", "let options = record_words(d) != n", "field_register(d, label)",
                 "range(sub(field_words(getn(field_slot(d, label), 1)), 1))", "stack_field(add(add(dest, 1), j), false)")
        s.expect("project_field", "let src = field_register(d, i)",
                 "for j in range(field_words(field)) { move_field(add(src, j), j) }")

        # Sixteen lanes. ARM skips x9 for far frame addressing. On x64
        # lanes 9..15 use the low words of xmm0..6 above the integer lanes.
        s.expect("arm_field", "if r < 9 { r } else { add(r, 1) }")
        s.expect("record_reg", "if r < 3 { r } else { add(r, 3) }")
        s.expect("stack_field", "| arm_field(r)", "if r > 8", "emit(4 | mul(sub(r, 9), 8))",
                 "if !push { discard(1) }", "let reg = record_reg(r)")
        s.expect("move_field", "mul(arm_field(src), 32) | arm_field(dest)", "if src > 8 || dest > 8",
                 "if src > 8 && dest > 8", "emit(192 | mul(sub(dest, 9), 8) | sub(src, 9))",
                 "let vector = sub(if src > 8 { src } else { dest }, 9)")
        s.expect("update_frame_copy", "arm_slot(add(base, i), false, 9); word(4162785257)")
        s.expect("header", "if t >= 5 && (is_result(t) || is_option(t)) { inc(99) }",
                 "put(v, 2, add(128, count))", "add(count, type_width(getn(v, 1)))",
                 "must(words <= add(16, cell(99)),", "if words > n { reserve_slots(sub(words, n)) }")
        s.expect("indexed_argument", "product_argument(expected, t); push_fields(type_width(t))")
        s.expect("push_fields", "range(sub(n, 1)) { stack_field(sub(sub(n, 1), i), true) }")
        s.expect("pop_fields", "range(sub(n, 1)) { stack_field(add(i, 1), false) }")
        s.expect("load_product", "let n = type_width(d)", "range(sub(n, 1))",
                 "local(add(slot, sub(sub(n, 1), i)), false)", "push_value()", "local(slot, false)", "pop_fields(n)")
        s.expect("store_product", "range(type_width(d))", "read_field(i)", "local(add(slot, i), true)")

    def span_tables(self, m, slots):
        s = self.source
        span = s.number("unbounded_type", "let span = put_cell(#, 0)")
        count = s.number("block", "save(13, cell(#))")
        length = s.number("literal", "set(#, sub(add(pc(), 4194304), address))")
        local = s.number("bind", "if t == 6 || t == 9 { put(#, index, 0) }")
        loans = s.number("overlaps_loan", "let span = getn(#, i)")
        m.cells("current loan fact", span)
        m.cells("live loan count", count)
        m.cells("decoded literal length", length)
        m.cells("local facts", local, slots)
        m.cells("loan spans", loans, slots)

        # A successful bind reserves at least one local before publishing
        # at most one loan. Its descriptor index need not equal stack depth.
        s.expect("bind", "let index = cell(7)", f"if add(index, type_width(t)) > {slots} {{ stop(",
                 f"put({local}, index, 0)",
                 f"if cell(1718784) != 0 && loan_product(t) {{ put({local}, index, 0) }}",
                 "put_cell(7, wrap_add(index, 1))")
        s.expect("bind_value", "bind(name, t, slot)")
        s.expect("loan_product", "t == 1 || t == 2 || t == 3 || t == 16 || is_option(t) || is_result(t) || is_record(t)")
        read = f"set({span}, getn({local}, sub(v, variable(0)) / 7))"
        s.expect("read_name", "let v = lookup(t)", "let ty = getn(v, 1)",
                 f"if ty == 6 || ty == 9 {{ {read} }}",
                 f"if cell(1718784) != 0 && loan_product(ty) {{ {read} }}")
        s.expect("statements", "let slot = cell(7); bind_value(f(2), cell(9), slot, cell(1718785));"
                 f"if (cell(9) == 6 || cell(9) == 9) && cell({span}) != 0 {{"
                 f"put({local}, slot, cell({span})); if cell(9) == 9 {{ push_loan() }} }}",
                 f"if cell(1718784) != 0 && cell({span}) != 0 && loan_product(cell(9)) {{"
                 f"if loan_record(cell(9)) {{ bind_fields(slot) }} else {{ put({local}, slot, cell({span})) }} }}",
                 "if is_product(cell(9)) { reserve_fields(cell(9))")
        # Slice iteration reserves one anonymous source slot, then opens
        # the loan after the body block has saved the outer loan count.
        s.expect("collection_limit", "let source = add(index, 2)",
                 "let end = add(add(source, type_width(ty)), if is_option_array(ty) { 2 } else { 1 })",
                 f"require(end <= {slots},", "store_product(source, ty)")
        s.expect("collection_item", "reserve_slots(type_width(ty))", "let slot = cell(7)",
                 "bind(f(5), item, slot)", "reserve_fields(item)")
        s.expect("loop_start", "collection_item(index, f(8))", "let borrowing = f(4) == 0 && f(8) == 9",
                 "block(if f(4) == 1 { f(8) } else { 4 }); if borrowing { begin_loan();"
                 f"if cell({span}) != 0 {{ push_loan() }} }}")
        s.expect("push_loan", f"put({loans}, cell({count}), cell({span})); inc({count}) }}")
        s.expect("overlaps_loan", f"fold i in range(cell({count})) with found = false {{"
                 f"let span = getn({loans}, i)", f"span != {WORKSPACE + 1} && base < end")

        # Restarts discard the whole frame chain. A block restores both
        # counts before the next arm can reuse the slots.
        s.expect("compile_body", "header()", "while cell(8) != 0", "let s = cell(cell(8))",
                 "if s == 6 {", "argument(p, record_type)", "if s <= 12 { statements(s) }",
                 "if s == 40 { finish_body() }")
        s.expect("header", "set(7, 0)", f"set(1718787, 0); set({count}, 0);", "put_cell(8, root)", "block(ret)")
        s.expect("block", "let p = enter(10)", "put_cell(wrap_add(p, 1), cell(7))",
                 f"if cell(1718784) != 0 {{ save(13, cell({count})) }}",
                 "if must_use() { save(12, 0) }")
        s.expect("end_block", "let p = cell(8)", "restore_locals(f(1))",
                 f"if cell(1718784) != 0 {{ set({count}, f(13)) }}", "put_cell(8, wrap_sub(p, 16))")
        s.expect("restore_locals", "set(7, count)")
        s.expect("result_type", "unbounded_type(t)")
        s.expect("literal", "let address = add(pc(), 4194304)", "emit(c)",
                 f"if cell(1718784) != 0 {{ set({length}, sub(add(pc(), 4194304), address)) }}; emit(0)")
        s.expect("simple", "if k == 3 { literal(t); result_type(3);"
                 f"if cell(1718784) != 0 {{ set({span}, add(cell({length}), 1)) }}")
        # Positions use zero for unknown and a distinct sentinel above
        # one-past-end, even for a literal whose successor would wrap.
        s.expect("position_fact", "if cell(17) == cell(18) {"
                 f"if cell(17) <= {WORKSPACE} {{ add(cell(17), 1) }} else {{ {WORKSPACE + 2} }}"
                 f"}} else {{ if transfer_interval(cell({span})) {{ 0 }} else {{ cell({span}) }} }}")
        s.expect("integer_literal", f"put_cell({span}, 0)", "put_cell(17, value)", "put_cell(18, value)")
        s.expect("span_operand", f"if t == 6 || t == 9 {{ cell({span}) }}",
                 "if t == 1 { sub(position_fact(), 1) }",
                 f"if t == 3 && f(4) == 0 {{ wrap_sub(cell({span}), 1) }}")
        self.field_facts(span, local)
        self.tagged_facts(span, local)

    def field_facts(self, span, local):
        s = self.source
        # Every logical field consumes at least one checked local slot.
        # Extra words for options and arrays are anonymous and need no additional pair.
        s.expect("reserve_fields", "reserve_slots(sub(type_width(t), 1))")
        s.expect("reserve_slots", "let start = cell(7)", "set(variable(add(start, i)), 0)", "set(7, add(start, n))")
        # The upper seven bits of a temporary span point to earlier
        # logical fields sharing an expired descriptor. Only origins and
        # the low 57 span bits survive in the local table.
        scale = 1 << 57
        s.expect("field_span", f"fact & {scale - 1}")
        s.expect("bind_fields", "let scale = origin_bit(slot)", "let saved = copy_field_loans(dest, 0, false)",
                 "fold i in range(getn(d, 1))", "if slice_field(t, i)", "let p = add(dest, mul(i, 2))",
                 "let fact = getn(p, 1)", f"let bits = mul(scale, origin_bit(i) | (fact / {scale}))",
                 "set(p, cell(p) | bits)", "put(p, 1, field_span(fact))",
                 "put(variable(slot), 5, roots)", f"put({local}, slot, dest)")
        s.expect("loan_record", "is_record(t) && !is_enum(t)")
        s.expect("copy_field_loans", "fold i in range(getn(d, 1))", "let p = add(dest, mul(i, 2))",
                 "if (replaced & origin_bit(i)) == 0", "if slice_field(t, i)",
                 "let fact = field_fact(t, i, replaced)", "set(p, field_origins(i)", "put(p, 1, if join",
                 "let prior = getn(p, 1)", "let shared = (prior | fact) ^ field_span(prior | fact)",
                 "shared | joined_span(field_span(prior), field_span(fact))",
                 "let position = field_value(i); set(p, 0);"
                 "put(p, 1, if join { joined_span(getn(p, 1), position) } else { position })")
        s.expect("field_origins", f"let row = cell({span})", "if row == 0", "getn(row, mul(i, 2))")
        s.expect("field_value", f"let row = cell({span})",
                 "if row == 0 { 0 } else { getn(row, add(mul(i, 2), 1)) }")
        s.expect("field_fact", f"let row = cell({span})", "let p = add(row, mul(i, 2))",
                 "let fact = field_value(i)", f"let prior = fact / {scale}",
                 "fold j in range(i) with bits = prior", "slice_field(t, j)", "getn(row, mul(j, 2))",
                 "bits | origin_bit(j)", f"field_span(fact) | mul(aliases & (255 ^ replaced), {scale})")
        s.expect("project_field", "let i = field_index(d, key)", "if i == 8 { stop(",
                 "if cell(1718784) != 0 && (ty == 1 || slice_payload(ty))",
                 "let roots = if ty == 1 { 0 } else { field_origins(i) }",
                 "let fact = field_span(field_value(i))", "result_type(ty)", "set(1718785, roots)", f"set({span}, fact)")

    def tagged_facts(self, span, local):
        s = self.source
        # Up to 25 address bits above a 32-bit length. Six high bits
        # accommodate a one-based enum or option tag above a result tag.
        tag = 1 << 58
        s.expect("slice_span", "alias_packed(a, b)", "narrow_span(a, b, getn(args, 2))")
        s.expect("alias_packed", f"if length == 0 {{ {1 << 31} }}", f"span_fits(base, length, {WORKSPACE})",
                 "mul(base, 4294967296) | length")
        s.expect("loan_tag", f"fact / {tag}")
        s.expect("tagged_loan", f"let fact = cell({span})", "let nested = is_enum(payload) || is_option(payload)",
                 "if nested { mul(loan_tag(fact), 4) }", f"if payload == 6 || nested {{ fact & {tag - 1} }}",
                 f"mul(add(tag, inner), {tag}) | span")
        s.expect("payload_loan", f"let span = fact & {tag - 1}", "if ty == 6 { span }",
                 "if is_enum(ty) || is_option(ty)",
                 f"mul(loan_tag(fact) / 4, {tag}) | span")
        s.expect("match_arm", "let slot = cell(7)", "bind_value(name, ty, slot, f(12))",
                 "if cell(1718784) != 0 && (ty == 6 || is_enum(ty) || is_option(ty))",
                 "let fact = getn(call_loans(), 1)", "if (loan_tag(fact) & 3) == (if success { 1 } else { 2 })",
                 f"put({local}, slot, payload_loan(fact, ty))")
        s.expect("variant_arm", "let slot = cell(7)", "bind_value(key, ty, slot, f(12))",
                 "let loans = call_loans()", "let fact = getn(loans, 1)",
                 f"if ty == 6 {{ put({local}, slot, payload_loan(fact, ty)) }}")
        s.expect("try_binding", f"let fact = cell({span})",
                 f"set({span}, if (loan_tag(fact) & 3) == 1 {{ payload_loan(fact, success) }} else {{ 0 }})")
        self.enum_guards(span, local, tag)
        self.returned_slices(span, local)

    def enum_guards(self, span, local, tag):
        s = self.source
        # Word one can lose its selection after a guard. Word two keeps
        # the original subject until a guard is known to succeed.
        s.expect("variant_payload", "tagged_loan(add(i, 1), cell(9)) | if cell(9) == 1 { position_fact() } else { 0 }",
                 "result_type(f(2))", f"set({span}, fact)")
        s.expect("variant_match", "set(call_loans(), 0)", f"put(call_loans(), 1, cell({span}))",
                 f"put(call_loans(), 2, cell({span}))")
        s.expect("variant_arm", "let subject = if cell(1718784) != 0 && ty == 1 { add(call_loans(), 2) } else { 0 }",
                 "let selected = subject != 0 && loan_tag(cell(subject)) == add(i, 1)",
                 f"if selected {{ put({local}, slot, cell(subject) & {tag - 1}) }}",
                 "let guard = enter(57)", "put(guard, 9, if selected { subject } else { 0 })")
        s.expect("conditional", f"set(call_loans(), loan_tag(cell({span})))",
                 "if s == 57 && f(9) != 0 && cell(call_loans()) == 1 { set(f(9), 0) }")
        s.expect("infix", f"save(9, loan_tag(cell({span})))", f"priority <= 4 {{ save(9, cell({span})) }}")
        s.expect("position_test", "let left = if f(5) == f(6) { f(5) } else { sub(f(9), 1) }",
                 "let right = sub(position_fact(), 1)", f"if left > {WORKSPACE} || right > {WORKSPACE} {{ 0 }}")
        s.expect("apply_operator", f"let right = cell({span})", "unbounded_type(2)",
                 "if f(9) == priority || loan_tag(right) == priority", f"set({span}, tagged_loan(priority, 0))",
                 "position_test(op, symbol)", "result_type(2)", f"set({span}, outcome)")
        s.expect("skipped_position", f"let depth = sub(cell(8), {self.root}) / 16", "let loans = call_loans()",
                 "fold i in range(depth)", "let p = sub(cell(8), mul(add(i, 1), 16))",
                 "getn(p, 9) == getn(p, 4)", "cell(sub(loans, mul(add(i, 1), 3)))")
        s.expect("read_name", f"if ty == 1 && cell(1718784) != 0 && cell({span}) != 0 && skipped_position()"
                 f"{{ set({span}, 0) }}")

    def returned_slices(self, span, local):
        s = self.source
        # Bits 26..30 encode the one-based formal above the length.
        # A relative span must never enter the absolute loan stack.
        scale = 1 << 26
        s.expect("slice_parameter", f"(span / {scale}) & 31")
        s.expect("header", "if cell(1718784) != 0 && caps == 0 && is_enum(ret)", "for i in range(n)",
                 f"if getn(variable(i), 1) == 6 {{ put({local}, i, mul(add(i, 1), {scale})) }}")
        s.expect("statements", "if f(3) == 9", "begin_loan()")
        s.expect("begin_loan", f"if slice_parameter(cell({span})) != 0 {{ set({span}, 0) }}", "set(9, 9)")
        s.expect("narrow_span", f"let length = parent & {scale - 1}", "let param = slice_parameter(parent)",
                 f"if length == 0 && count != 0 && span_fits(start, count, {WORKSPACE})",
                 "parent | mul(start, 4294967296) | count", "span_fits(start, count, length)")
        s.expect("finish_body", "if cell(1718784) != 0 && cell(10) == 0 && cell(9) == ret && is_enum(ret) &&"
                 "(f(9) | f(10) | f(11)) == 0", f"let fact = cell({span})", "let tag = loan_tag(fact)",
                 "if tag != 0 && getn(field_slot(ret, sub(tag, 1)), 1) == 6 && payload_loan(fact, 6) != 0",
                 "save(9, 128); save(10, fact)", "request_order()")
        s.expect("wrapped_loan", "let row = loan_pairs(d)",
                 "if cell(1718788) == 0 || d < cell(1718788) || cell(row) != 128 { 0 }",
                 "let fact = getn(row, 1)", "let span = payload_loan(fact, 6)", "let param = slice_parameter(span)",
                 "let parent = getn(argument_origins(), sub(param, 1))", f"let count = span & {scale - 1}",
                 "narrow_span(parent, span / 4294967296, count)", "if (view & 4294967295) == 0 { 0 }",
                 "(fact ^ span) | view")
        s.expect("emit_known", f"if is_enum(ret) && getn(d, 4) == 0 {{ set({span}, wrapped_loan(d)) }}")

    def field_scratch(self, span):
        s = self.source
        # The positional count or last label selects one of eight pairs.
        # An excess positional argument has a zero row, even if its operand
        # was valid. Reject it before storing the first cell past the row.
        s.expect("record_field_index", "let count = f(4)", "let i = field_index(d, key)",
                 "if i == 8 { stop(", "save(10, mul(f(10), 8) | i)", "else { count }")
        s.expect("argument_expr", "let n = record_field_index(record_type)",
                 "let p = if n < cell(wrap_add(record_type, 1)) { field_slot(record_type, n) } else { 0 }",
                 "put_cell(wrap_add(frame, 12), p)", "expr(1, expected)")
        s.expect("constructor_argument", "let p = cell(wrap_add(cell(8), 12))", "if p == 0 { stop(",
                 "if cell(1718784) != 0 {",
                 "let i = if f(9) == 0 { f(4) } else { f(10) & 7 }",
                 "let dest = add(argument_origins(), mul(i, 2))", "if cell(9) == 6 || type_variable(cell(9))",
                 "set(dest, cell(1718785))",
                 f"put(dest, 1, if cell(9) == 6 {{ cell({span}) }} else {{ 0 }})",
                 "let loans = call_loans()", "put(loans, 2, getn(loans, 2) | cell(1718785))",
                 "set(dest, 0); put(dest, 1, if cell(9) == 1 { position_fact() } else { 0 })")
        s.expect("invoke", "result_type(record_instance(record_type, f(15)))", "if cell(1718784) != 0 {",
                 "set(1718785, getn(call_loans(), 2))", f"set({span}, argument_origins())")
        s.expect("record_update", "let tracked = cell(1718784) != 0;",
                 "if tracked { copy_field_loans(argument_origins(), f(9), false) }",
                 "result_type(base)", "if tracked {", f"set({span}, argument_origins())")
        # A branch owns the same row throughout its arms. Its selector and
        # saved input occupy the first two cells of a separate three-word row.
        s.expect("match_step", "set(call_loans(), if success", f"put(call_loans(), 1, cell({span}))")
        s.expect("joined_span", "let choice = cell(call_loans())",
                 "if choice == 1 || prior == current { prior } else { if choice == 2 { current } else { 0 } }")
        fact = f"if cell(9) == 1 {{ position_fact() }} else {{ cell({span}) }}"
        s.expect("save_bounds", "if cell(1718784) != 0 && loan_product(cell(9))", "if loan_record(cell(9))",
                 "copy_field_loans(argument_origins(), 0, false)", f"set({span}, argument_origins())",
                 f"set(argument_origins(), {fact})")
        s.expect("merge_bounds", "if cell(1718784) != 0", "if loan_record(cell(9))",
                 "copy_field_loans(argument_origins(), 0, true)",
                 f"set({span}, argument_origins())", f"let fact = {fact}",
                 f"set({span}, joined_span(cell(argument_origins()), fact))")

    def byte_facts(self, span):
        s = self.source
        # A loop starting in the first expression frame can keep one
        # initialized interval. Three more cells hold recent single writes.
        n, term, area, value, recent = range(self.origins + 6, self.origins + 11)
        loop = self.root + 32
        s.expect("header", f"set({n}, 0); if cell(1718784) != 0 {{ forget_bytes()")
        s.expect("forget_bytes", f"for i in range(7) {{ put({n}, i, 0) }}")
        s.expect("prefix", 'save(14, if eat("") { if cell(1718784) != 0 { forget_bytes() }')
        s.expect("loops", "set(call_loans(), cell(17))", "forget_bytes()",
                 f"if cell(8) == {loop} && f(4) == 0 && cell(17) == cell(18) && cell(18) <= {WORKSPACE}"
                 f"{{ set({n}, cell(18)) }}", f"if cell({n}) != 0 {{"
                 f"if (f(10) | f(11)) != 0 {{ forget_bytes() }} else {{ set({n}, 0) }}")
        for fn in ("unbounded_type", "merge_bounds", "integer_literal"):
            s.expect(fn, f"if cell({n}) != 0 {{ set({term}, 0) }}")
        s.expect("read_name", f"if cell({n}) != 0 {{ set({term}, if v == variable(cell({loop + 3}))"
                 "{ 4294967296 } else { 0 }) }")
        s.expect("infix", f"if cell({n}) != 0 && priority > 4 {{ save(9, fill_term()) }}")
        s.expect("apply_operator", f"let term = if cell({n}) != 0 {{ fill_binary(symbol) }} else {{ 0 }}",
                 f"result_type(1); if term != 0 {{ set({term}, term) }}")
        s.expect("fill_term", f"if cell({term}) != 0 {{ cell({term}) }} else {{"
                 f"if cell(17) == cell(18) && cell(17) <= {WORKSPACE} {{ add(cell(17), 1) }} else {{ 0 }}")
        s.expect("fill_binary", "let left = f(9); let right = fill_term()", "right >= 2 && right <= 257",
                 "add(left, mul(sub(right, 1), 4294967296))")
        s.expect("fill_add", "add(term / 281474976710656, n) <= 255 { add(term, mul(n, 281474976710656)) }")
        s.expect("filled_byte", "let period = sub((term / 4294967296) & 65535, 1)",
                 "let x = add(term & 4294967295, i)", "add(term / 281474976710656, x % period)")
        s.expect("fill_fits", "let scale = (term / 4294967296) & 65535",
                 "if scale <= 1 { filled_byte(term, sub(n, 1)) <= 255 } else {"
                 "add(term / 281474976710656, sub(scale, 1)) <= 256")
        s.expect("argument", "if n == 0 {", f"if cell({n}) != 0 && f(14) != 0 && f(14) < fnbase(cell(29))",
                 "put(argument_origins(), 2, fill_term())")
        s.expect("remember_byte", f"let n = cell({n})", "let dest = getn(argument_origins(), 2)",
                 f"if cell(8) == {loop + 32} && cell({loop + 16}) == 11 && cell({area}) == 0",
                 f"span_fits(sub(dest, 4294967296), n, {WORKSPACE}) && fill_fits(term, n)",
                 f"set({area}, mul(sub(dest, 4294967296), 4294967296) | n); set({value}, term)",
                 "else { forget_bytes() }", f"if f(5) == at && at < {WORKSPACE} && cell(17) == cell(18)",
                 f"let span = cell({area})", f"if sub(at, span / 4294967296) < (span & 4294967295) {{ set({area}, 0) }}",
                 f"set({recent + 2}, cell({recent + 1})); set({recent + 1}, cell({recent}));"
                 f"set({recent}, mul(add(at, 1), 256) | cell(17))", "else { forget_bytes() }")
        s.expect("known_byte", f"let span = cell({area})", "if i < (span & 4294967295)",
                 f"add(filled_byte(cell({value}), i), 1)", "fold j in range(3)", f"let entry = getn({recent}, j)",
                 "entry / 256 == add(at, 1) { add(entry & 255, 1) }")
        s.expect("workspace_writer", "if d >= fnbase(cell(29)) { (getn(d, 5) & 8192) != 0 }")
        s.expect("workspace_value", "if (getn(d, 4) & 1) != 0 && workspace_writer(d)",
                 "set(125, cell(125) | 8192)", "remember_byte() } else { forget_bytes() }",
                 f"if cell({n}) != 0", "fill_add(getn(argument_origins(), 2), fill_term())",
                 f"f(8) < {WORKSPACE}", "known_byte(f(8))")
        s.expect("effects_step", "if cell(1718784) != 0 && (caps & 1) != 0 {"
                 "set(125, cell(125) | 8192); forget_bytes() }")
        s.expect("emit_known", "let value = if cell(1718784) != 0 { workspace_value(d) } else { 0 }",
                 f"if value != 0 {{ if cell({n}) != 0 {{ set({term}, value) }} else {{ set({span}, value) }} }}")

    def capture_paths(self, row, span):
        s = self.source
        body = self.root + 16
        s.expect("capture_path", f"fold i in range(sub(cell(8), {body + 16}) / 16) with path ="
                 f"if cell({body + 7}) == 0 {{ 1 }} else {{ 0 }}", f"let p = add({body + 16}, mul(i, 16))",
                 "let s = cell(p)", "s == 5 || s == 6 || s == 50 || s == 51 || s == 52",
                 "s == 7 && getn(p, 14) == 0", "s == 3 && (getn(p, 4) >= 3 ||"
                 "(getn(p, 9) != 0 && getn(p, 9) != getn(p, 4)))", "if s == 22 { 3 }",
                 "(s == 11 || s == 12) && getn(p, 7) == 0")
        s.expect("straight_capture", "capture_path() == 1")
        s.expect("apply_operator", f"if cell({row}) >= 3 && integer_type(f(3)) && f(5) == f(6) && lo == hi",
                 "comparison_tag(op, symbol, f(5), lo)", f"if cell({row}) >= 3 && f(3) == 2 && f(9) != 0",
                 f"comparison_tag(op, symbol, f(9), cell({span}))")
        s.expect("conditional", f"if s == 7 && f(14) == 0 {{ put(call_loans(), 1, cell({row}))",
                 f"put(call_loans(), 2, cell({row})); set({row}, getn(call_loans(), 1))",
                 f"join_capture(cell({row}), getn(call_loans(), 1))",
                 f"join_capture(getn(call_loans(), 2), cell({row}))")
        s.expect("join_capture", "let choice = cell(call_loans())", f"set({row}, yes)", f"set({row}, no)",
                 f"set({row}, joined_output(yes, no))")
        incoming = self.origins + 15
        s.expect("loop_start", f"if cell(1718784) != 0 {{ put(call_loans(), 1, cell({row}));"
                 f"put(call_loans(), 2, cell({incoming})) }}")
        s.expect("loops", "save(9, cell(18))", "set(call_loans(), cell(17))", "repeat_capture()")
        s.expect("repeat_capture", f"set({row}, repeat_output(getn(call_loans(), 1), cell({row}),"
                 f"transfer_high(cell({row + 2}))))",
                 f"set({incoming}, repeat_output(getn(call_loans(), 2), cell({incoming}), {WORKSPACE // CELL}))")
        s.expect("repeat_output", "let lo = cell(call_loans()); let hi = f(9)",
                 "if hi == 0 || (after == 2 && lo == 0) { entry }", "(f(10) | f(11)) != 0",
                 "let param = cell(argument_origins())", "counted_output(entry, step, lo, hi, cap)")

    def capture_state(self, row, span):
        s = self.source
        self.capture_paths(row, span)
        # The root never calls a function. Its three call-loan words hold
        # the capture state, destination and capacity across nested calls.
        dest, cap, incoming = range(self.origins + 13, self.origins + 16)
        capacity = WORKSPACE // CELL
        s.expect("header", "set(125, 0)", "while cell(7) < 16", "set(125, 32768)",
                 "must(words <= add(16, cell(99))", "if cell(1718784) != 0 { forget_bytes();"
                 f"set({row}, 0); set(1718812, 0); set({incoming}, if (caps & 4) != 0 {{ 3 }} else {{ 0 }}) }}")
        s.expect("argument", "if n == 0 {", "put_cell(wrap_add(p, 5), cell(18))",
                 "put_cell(wrap_add(p, 8), cell(17))",
                 "if cell(1718784) != 0 && (f(14) == 0 || (f(14) < fnbase(cell(29)) && (getn(f(14), 4) & 4) != 0)) {"
                 f"if t == 3 {{ save(8, cell({span})) }};"
                 f"if t == 1 && cell(17) != cell(18) && cell({span}) != 0 && cell({span}) <= {WORKSPACE + 1} {{"
                 f"save(8, sub(cell({span}), 1)); save(5, f(8)) }}")
        s.expect("invoke_known", "if cell(1718784) != 0 && (caps & 4) != 0 && capture_overlap(d)",
                 "note_dependency(d)", "emit_known(d, slots, at)")
        s.expect("emit_known", f"call_summary(d) == 16 && capture_path() != 0 {{ set({row}, 2) }}")
        s.expect("effects_step", "(caps & 4) != 0 { if !capture_summary(d) {"
                 "if cell(base) == 1 && known_output(d) { append_output(d) } else { unknown_capture(true) }")
        s.expect("known_output", "cell(1718788) != 0 && d >= cell(1718788) && cell(loan_pairs(d)) == 130")
        s.expect("incoming_capture", f"cell({incoming}) >= 3")
        s.expect("unknown_capture", f"if cell({row}) != 2 {{ if may_begin {{ set({row}, 1) }}",
                 f"if cell({row}) >= 3 {{ set({row}, 20971523) }}",
                 f"if incoming_capture() {{ set({incoming}, 20971523) }}")
        # The first event has a dedicated header and two full transfer
        # operands. Later events use the same encoding in the store pool.
        s.expect("stage_capture", f"let state = cell({row})",
                 f"let header = 10 | mul(state, 256) | mul(cell({incoming}), {1 << 34}) | mul(mode, {1 << 60})",
                 f"let dest = if state >= 3 {{ cell({row + 1}) }} else {{ 0 }}",
                 f"let cap = if state >= 3 {{ cell({row + 2}) }} else {{ 0 }}",
                 f"if cell(1718812) == 0 {{ set(1718812, header); set({dest}, dest); set({cap}, cap) }}",
                 "stage_write(header, dest, cap)")
        s.expect("committed_overlap", f"let state = cell({row}); let dest = cell({row + 1}); let cap = cell({row + 2})",
                 "let start = transfer_low(dest); let limit = transfer_high(cap)",
                 "sub(state & 8388607, 3)", f"!span_fits(start, transfer_low(cap), {capacity}) || start >= {capacity}",
                 f"let last = sub({capacity}, transfer_low(cap))", "overlaps_cells(start, size)",
                 "store_overlap(d, argument_origins(), mul(start, 8), mul(size, 8))")
        s.expect("commit_capture", f"let state = cell({row}); let eager = !conditional && straight_capture()",
                 "stage_capture(if eager { 0 } else { 2 })", "state >= 3 && committed_overlap(d, local)",
                 f"if eager {{ set({incoming}, 0); set({row}, 0) }}", "unknown_capture(state != 0)")
        s.expect("replay_capture", f"if cell({row}) == 2 || skipped_position()",
                 f"let incoming = bind_output((header / {1 << 34}) & 67108863, {capacity})",
                 f"let mode = header / {1 << 60}", f"set({incoming}, extend_output(cell({incoming}), incoming))",
                 f"if cell({row}) == 0 {{ let args = argument_origins();"
                 "let start = transfer_address(args, dest); let size = transfer_address(args, cap)",
                 f"set({row}, bind_output((header / 256) & 67108863, transfer_high(size)))",
                 f"set({row + 1}, start); set({row + 2}, size)", f"set({row}, extend_output(cell({row}), incoming))",
                 "if mode == 1", "commit_capture(d, false, mode == 2)")
        s.expect("capture_summary", "let header = cell(loan_pairs(d))", "(header & 255) == 10 || (header & 767) == 518")
        s.expect("capture_overlap", f"let state = cell({row})", "if state == 2 || skipped_position() { false }",
                 "if d >= fnbase(cell(29)) { if !capture_summary(d)",
                 "if known_output(d) { append_output(d) } else { unknown_capture((getn(d, 5) & 16384) != 0) }",
                 "commit_capture(d, true, false)",
                 "if state == 0 { let dest = cell(argument_origins()); let cap = getn(argument_origins(), 1)",
                 f"if !straight_capture() {{ set({row}, 1) }}",
                 f"span_fits(transfer_low(dest), transfer_low(cap), {capacity}) {{"
                 f"set({row}, 3); set({row + 1}, dest); set({row + 2}, cap) }}", "else { append_output(d) }")
        s.expect("append_output", f"let state = cell({row})", "if state >= 3 || incoming_capture()",
                 "let path = capture_path()", "if incoming_capture() {"
                 f"if path == 1 || path == 3 {{ append_prefix({incoming}, d) }} else {{ set({incoming}, 20971523) }}",
                 f"if state >= 3 {{ if path == 0 {{ set({row}, 20971523) }} else {{ append_prefix({row}, d)")
        s.expect("append_prefix", "if d >= fnbase(cell(29)) { set(p, extend_output(cell(p),"
                 f"bind_output(getn(loan_pairs(d), 1), {capacity}))) }} else {{ capture_output(p, d) }}")
        s.expect("capture_count", "if cell(17) == cell(18) { cell(17) } else { sub(position_fact(), 1) }")
        s.expect("capture_output", "let prior = cell(p); set(p, 3)",
                 "inc(p)", "let n = capture_count()", "set(p, add(cell(p), n))",
                 "if line { inc(p) }", "set(p, add(cell(p), sub(f(8), 1)))",
                 "if negative { inc(p) }", "if i == 0 || n != 0 { inc(p) }", "set(p, extend_output(prior,")
        empty = "if cell(1718784) != 0 && (f(9) | f(10) | f(11)) == 0"
        s.expect("finish_body", f"if cell({row}) != 0 && cell({row}) != 2 && (cell(10) & 1) != 0 {{ stage_capture(1) }}",
                 empty + " && cell(1718812) != 0 { save(9, cell(1718812));"
                 f"save(10, cell({dest})); save(11, cell({cap})) }}",
                 empty + f" && incoming_capture() && (cell(125) & 16384) == 0 && cell({row}) != 2 {{"
                 f"save(9, 130); save(10, cell({incoming})) }}", "request_order()")
        # Bits 13..15 are independent of the five extra-word bits.
        # Both direct calls and deferred recovery unpack the same arity.
        s.expect("note_dependency", "let flags = getn(d, 5) & 57344",
                 "if flags != 0 { set(125, cell(125) | flags) }",
                 "if cell(1718784) != 0 && d < fnbase(cell(29))", "set(125, cell(125) | 16384)")
        s.expect("finish_body", "slots | cell(125) | wrap_mul(tag, 65536) | summary | returned")
        s.expect("register", "put_cell(wrap_add(p, 5), count)")
        s.expect("callback_error", "(getn(d, 5) & 32768) != 0")
        s.expect("emit_known", "discard(add(f(4), (slots / 256) & 31))")
        s.expect("plan", "put(base, 67, if on_error { (getn(d, 5) / 256) & 31 }")
        s.expect("perform", "let words = add(1, getn(base, 67))", "discard(add(services, words))")

    def store_summaries(self, origins):
        s = self.source
        # The root owns a three-word candidate at offsets 13..15. The
        # body block immediately above it has a separate try site at 7.
        candidate = self.root + 13
        body = self.root + 16
        s.expect("block", "let p = enter(10)", "put_cell(wrap_add(p, 7), 0)")
        s.expect("try_binding", "if f(7) == 0", "save(7, site)")
        s.expect("straight_store", f"cell({body + 7}) == 0 && fold i in range(sub(cell(8), {body + 16}) / 16)",
                 f"let state = cell(add({body + 16}, mul(i, 16)))",
                 "eager && (state == 6 || state == 50 || state == 51)")
        # Step zero always runs. Its selector word holds the input while
        # later steps retain their original descriptor and selector pairs.
        s.expect("plan", "for i in range(mul(2, n)) { put(base, add(3, i), getn(prev, add(3, i))) }",
                 "put(base, add(3, mul(2, n)), d)", "put(base, add(4, mul(2, n)), if on_error")
        s.expect("special_call", "save(3, handler(1))", "save(4, 1)", "save(6, cursor())", "state(50)")
        s.expect("effects_step", "if s == 51", "let services = f(5)",
                 "if cell(1718784) != 0 { put(argument_origins(), f(4), deferred_operand(getn(f(3), 3), ty)) }",
                 "save(4, add(f(4), 1))", "if services >= 10", "save(5, services % 10)",
                 "save(6, cursor())", "state(51)", "let base = f(3)", "let d = getn(base, 3)",
                 "if cell(1718788) != 0 && d >= cell(1718788) && helper_write(d)", "perform(base)",
                 "let input = if cell(1718784) != 0 { deferred_operand(f(3), ty) } else { 0 }",
                 "let base = plan(0, f(3), false); put(base, 4, input); result_type(base)",
                 "save(3, ty)", "if cell(1718784) != 0 { set(argument_origins(), getn(ty, 4)) }",
                 "save(4, 1)", "save(5, getn(ty, 1))", "save(6, cursor())", "state(51)")
        s.expect("store_slot", f"if cell({candidate}) == 0 || cell({candidate}) == 255"
                 f"{{ {candidate} }} else {{ {origins + 3} }}")
        s.expect("remember_store", "let row = store_slot(); if cell(row) == 0 { if exits { set(row, 255) }",
                 "let eager = straight_store() || (alias_pointer(target) != 0 && payload_store(target))",
                 f"if eager && ((dest & 4294967295) < {WORKSPACE} || alias_pointer(dest) != 0) && (kind != 4 || view != 0)",
                 "(value <= 255 || (value & 4294967295) == 0)",
                 "set(row, kind | mul(value / 4294967296, 256)); put(row, 1, dest); put(row, 2, view)")
        # In a double store each header has 8 kind bits, 5 parameter
        # bits, 26 length bits and 25 base bits. Addresses use two lanes.
        s.expect("double_store", "let tag = cell(row) & 255; tag >= 65 && tag <= 68")
        s.expect("store_header", f"kind | mul(view & 4294967295, {1 << 13}) | mul(view / 4294967296, {1 << 39})")
        s.expect("store_view", f"((header / {1 << 13}) & {(1 << 26) - 1}) | mul(header / {1 << 39}, 4294967296)")
        s.expect("store_lane", f"(dest & 4294967295) | mul(dest / 4294967296, {WORKSPACE})")
        s.expect("lane_address", f"(lane & {WORKSPACE - 1}) | mul(lane / {WORKSPACE}, 4294967296)")

        self.transfers(origins, candidate)

        # A symbolic operand indexes one of up to 16 logical arguments.
        # Only the low byte of the packed arity counts formal descriptors.
        s.expect("header", "let n = cell(7)", "put_cell(wrap_add(root, 5),"
                 "wrap_add(n, wrap_mul(wrap_sub(words, n), 256)))")
        s.expect("read_name", "let v = lookup(t)", "put_cell(48, t)", "put_cell(49, v)")
        s.expect("store_operand", "let value = span_operand(t)",
                 "let first = if f(4) == 0 { add(f(2), 2) } else { f(6) }", "let v = cell(49)",
                 f"let formal = v >= variable(0) && v < variable(cell({self.root + 5}) & 255) && getn(v, 1) == t",
                 "let ref = mul(add(sub(v, variable(0)) / 7, 1), 4294967296)",
                 "if formal && cursor() == add(first, 1) && cell(48) == first { ref }",
                 "if formal && t == 1 && cursor() == add(first, 6) && cell(48) == add(first, 2)",
                 f"cell(1718790) == add(first, 4) && cell(1718791) < {WORKSPACE} && offset_call(first)",
                 "ref | cell(1718791)", "if formal || t == 9 { value } else { alias_operand(v, t, first, value) }")
        # Local descriptor word 6 can also hold a fold origin mask. Only
        # eager, immutable bindings can forward a parameter through it.
        s.expect("bind", "if cell(1718784) != 0 && (t == 1 || t == 6) { put(q, 6, 0) }")
        s.expect("statements", "if cell(1718784) != 0 { save(14, cursor()) }", "state(11)",
                 "bind_value(f(2), cell(9), slot, cell(1718785))",
                 "if cell(1718784) != 0 && f(6) == 0 && (cell(9) == 1 || cell(9) == 6) {"
                 "save(4, 1); save(6, f(14)); let operand = store_operand(cell(9));"
                 "if operand >= 4294967296 && operand != 18446744073709551615 &&"
                 "(cell(9) == 1 || (operand & 4294967295) == 0) { put(variable(slot), 6, operand) }")
        s.expect("alias_operand", "if v < variable(0) || v >= variable(cell(7)) || getn(v, 1) != t || getn(v, 6) == 0 ||"
                 f"(cell(8) >= {body + 16} && !straight_store()) {{ unknown }} else {{ let ref = getn(v, 6)",
                 "if cursor() == add(first, 1) && cell(48) == first { ref }",
                 "if t == 1 && cursor() == add(first, 6) && cell(48) == add(first, 2) &&"
                 f"cell(1718790) == add(first, 4) && cell(1718791) < sub({WORKSPACE}, ref & 4294967295) &&"
                 "offset_call(first) { add(ref, cell(1718791)) }")
        s.expect("store_address", "let param = dest / 4294967296", "if param == 0 { dest } else {"
                 "let base = getn(args, sub(param, 1))", "let delta = dest & 4294967295",
                 f"if !transfer_interval(base) && span_fits(base & 4294967295, delta, {WORKSPACE}) {{ add(base, delta) }}")
        s.expect("store_overlap", f"count != 0 && span_fits(start, count, {WORKSPACE}) && (overlaps_loan(start, count) ||",
                 "fold i in range(f(4)) with digits = getn(d, 2) {"
                 "let j = sub(f(4), add(i, 1)); let view = getn(args, j)", "digits % 10 == 9")

        # Only the user branch dereferences a published row. Its low byte
        # must be nonzero before interpreting the remaining cells as operands.
        s.expect("helper_write", "let args = argument_origins()", "if d < fnbase(cell(29)) {",
                 "let slot = store_slot(); let kind = store_kind(f(2))",
                 "if transfer_kind(kind) { let dest = if kind == 9 { getn(args, 1) } else { cell(args) };"
                 "let aux = if kind == 7 { 0 } else { getn(args, if kind == 5 { 1 } else { 2 }) };"
                 "let count = if kind == 9 { cell(args) } else { getn(args, if kind == 5 { 2 } else { 1 }) };"
                 "transfer_write(d, args, kind, dest, aux, count, false)",
                 "if cell(slot) == 0 { if kind != 0",
                 "let index = if kind == 4 { 1 } else { 0 }",
                 "remember_store(kind, getn(args, index), if kind == 4 { cell(args) } else { 0 },"
                 "if byte { getn(args, add(index, 1)) } else { 0 })",
                 "if call_summary(d) == 16 { set(slot, 255) }",
                 "false } } else { let row = loan_pairs(d);"
                 "if cell(1718788) == 0 || d < cell(1718788) || (cell(row) & 255) >= 128 { false } else {"
                 "if (cell(row) & 255) == 0 {"
                 "(cell(row) & 512) != 0 && pair_write(row, args) } else {"
                 "let header = cell(row); let address = getn(row, 1); let tail = getn(row, 2); let tag = header & 255;"
                 "if tag == 10 { replay_capture(d, header, address, tail) } else { if transfer_kind(tag) {"
                 "helper_transfer(d, args, header, address, tail) } else {",
                 "if double_store(row) {"
                 "let first = fixed_write(d, args, header, lane_address(address & 4294967295), store_view(header), f(8));"
                 "first == 1 || (first == 0 &&"
                 "fixed_write(d, args, tail, lane_address(address / 4294967296), store_view(tail), f(5)) == 1)",
                 "if tag >= 1 && tag <= 4 { fixed_write(d, args, header, address, tail, f(8)) == 1")
        s.expect("fixed_write", "let kind = header & 7; let operand = (header / 256) & 31",
                 "let addr_node = alias_pointer(address)",
                 "let dest = if addr_node != 0 { resolve_alias(args, addr_node) } else { alias_address(args, address) }",
                 "let value = if operand == 0 { 0 } else { getn(args, sub(operand, 1)) }",
                 "let formal = saved != 0 && (saved & 4294967295) == 0",
                 "let view_node = alias_pointer(original)",
                 "let view = if view_node != 0 { resolve_alias(args, view_node) } else {"
                 "if formal { getn(args, sub(saved / 4294967296, 1)) } else { saved } }",
                 "if remember_store(kind, dest, view, value) { 2 }", "store_overlap(d, args,", "store_overlap(d, args,")

    def transfers(self, origins, candidate):
        s = self.source
        # The root never parses arguments. Its first three operands
        # hold the first transfer until the summary is published.
        s.expect("store_kind", 'is_at(name, "") { 5 }', 'is_at(name, "") { 7 }',
                 'is_at(name, "") { 8 }', 'is_at(name, "") { 9 } else { 0 }')
        s.expect("transfer_range", f"let low = if lo > {WORKSPACE} {{ {WORKSPACE + 1} }} else {{ lo }}",
                 f"let high = if hi > {WORKSPACE} {{ {WORKSPACE + 1} }} else {{ hi }}",
                 f"{1 << 52} | mul(low, {1 << 26}) | high")
        s.expect("transfer_interval", f"x >= {1 << 52} && x < {1 << 53}")
        s.expect("transfer_low", "if transfer_interval(x) { (x / 67108864) & 67108863 }",
                 "if x < 4294967296 { x } else { 0 }")
        s.expect("transfer_high", "if transfer_interval(x) { x & 67108863 }",
                 f"if x < 4294967296 {{ x }} else {{ {WORKSPACE + 1} }}")
        s.expect("transfer_operand", "let x = store_operand(t)", "if transfer_interval(fact)",
                 "let low = transfer_low(fact); let high = transfer_high(fact)",
                 "if lo <= hi { transfer_range(lo, hi) }", "transfer_range(cell(17), cell(18))")
        s.expect("transfer_address", "if param == 0 || param > 16 { dest }",
                 "let base = getn(args, sub(param, 1))", f"if base >= {1 << 53}",
                 f"if delta != 0 && transfer_high(base) > {WORKSPACE}",
                 "transfer_range(add(transfer_low(base), delta), add(transfer_high(base), delta))")
        s.expect("transfer_kind", "kind == 5 || (kind >= 7 && kind <= 9)")
        s.expect("deferred_operand", "if tag >= 5 && tag <= 10 { transfer_operand(t) } else { store_operand(t) }")
        s.expect("remember_transfer", "let eager = !conditional && straight_store()",
                 "if cell(store_slot()) != 255 && (cell(1718797) != 0 ||"
                 "(eager && dest != unknown && aux != unknown && count != unknown))",
                 "let n = if count == unknown { transfer_range(0, unknown) } else { count }",
                 f"let header = kind | mul(n, 256) | if eager {{ 0 }} else {{ {1 << 63} }}",
                 f"if cell({candidate}) == 0 && cell({origins}) == 0 {{"
                 f"set({origins}, header); set({origins + 1}, dest); set({origins + 2}, aux) }}",
                 "stage_write(header, dest, aux)")
        s.expect("helper_transfer", "let dest = transfer_address(args, address); let aux = transfer_address(args, tail)",
                 f"let count = transfer_address(args, (header & {(1 << 63) - 1}) / 256)",
                 f"transfer_write(d, args, header & 255, dest, aux, count, header >= {1 << 63})")
        s.expect("transfer_fits", f"span_fits(hi, n, {WORKSPACE})", f"kind == 5 && span_fits(b, n, {WORKSPACE})")
        s.expect("transfer_write", "let least = transfer_low(count); let most = transfer_high(count)",
                 "if kind == 5 { sat_sub(limit, a) }", "if width == 0 || least > width || lo >= limit",
                 "remember_transfer(kind, dest, aux, count, conditional)",
                 "if !conditional && hi < add(lo, least) && transfer_fits(kind, lo, hi, aux, most) &&"
                 "store_overlap(d, args, mul(hi, scale), mul(sub(add(lo, least), hi), scale))",
                 "if cell(1718797) != 0 && (unknown_loan(d, args) ||"
                 "store_overlap(d, args, mul(lo, scale), mul(sub(end, lo), scale)))")

    def extended_stores(self, m):
        s = self.source
        # Above the 512 operand rows, a reusable triple and four control
        # words precede one pool. It has no fixed split between writes and
        # window bounds. Each allocator checks the other's tentative cursor.
        stage = s.number("remember_store", "if row == # { set(row, 0) }")
        saved, next_store, flags, unknown = range(stage + 3, stage + 7)
        start = s.number("header", f"set({saved}, #)")
        end = s.number("header", "set(1718798, #)")
        m.cells("extended store state", stage, 7, "strict")
        m.cells("store and window arena", start, end - start, "strict")
        s.expect("header", "if cell(1718784) != 0 {", "if cell(1718788) == 0 {"
                 f"set({saved}, {start}); set(1718798, {end}) }};"
                 f"set(1718799, cell(1718798)); set({stage}, 0); set({next_store}, cell({saved})); set({flags}, 0)")
        first, second = self.root + 13, self.origins + 3
        s.expect("store_slot", f"if cell({first}) != 0 && cell({first}) != 255 &&"
                 f"cell({second}) != 0 && cell({second}) != 255 {{ {stage} }}")
        s.expect("remember_store", "put(row, 2, view); stage_write(cell(row), dest, view);"
                 f"if row == {stage} {{ set(row, 0) }}")
        s.expect("stage_write", f"let p = cell({next_store})",
                 "let wide = (header & 255) == 10 || transfer_kind(header & 255) ||"
                 "((header & 255) == 4 && slice_parameter(tail) != 0) ||"
                 "alias_pointer(dest) != 0 || alias_pointer(tail) != 0",
                 f"let flags = add(cell({flags}), 8) | if wide {{ 4 }} else {{ 0 }}",
                 "let full = flags >= 24 || (flags >= 16 && (flags & 4) != 0)",
                 f"set({flags}, if full {{ flags | 1 }} else {{ flags }})",
                 f"if add(p, 3) > cell(1718799) {{ set({flags}, cell({flags}) | 2) }} else {{"
                 "set(p, header); put(p, 1, dest); put(p, 2, tail);"
                 f"set({next_store}, add(p, 3)) }}")
        s.expect("finish_body", f"if cell(1718797) != 0 && (f(9) | f(10) | f(11)) != 0 && cell({flags}) != 0",
                 f"pair_facts({self.root + 9}, {1 << 31})",
                 "if cell(1718784) != 0 && (f(9) | f(10) | f(11)) == 0 &&"
                 f"(cell({flags}) & 1) != 0 {{ save(9, 6 | mul(cell({flags}) & 2, 128) |"
                 "if cell(1718812) != 0 { 512 } else { 0 });"
                 f"save(10, cell({saved})); save(11, cell({next_store})) }}",
                 "request_order()", "for i in range(3) { put(pairs, i, f(add(9, i))) };"
                 f"if (f(9) & 255) == 6 {{ set({saved}, f(11)) }};"
                 "let kind = f(9) & 255; if kind == 6 || kind == 4 || kind == 132 { set(1718798, cell(1718799)) }")
        s.expect("helper_write", f"set({unknown}, 0)", "if cell(1718797) != 0 && cell(1718788) != 0",
                 f"(pair_facts(pairs, 0) & {1 << 31}) != 0 {{ uncertain_write() }}",
                 "tag == 6 && extended_write(d, args, row)")
        s.expect("extended_write", "let first = getn(row, 1); let n = sub(getn(row, 2), first) / 3",
                 "fold i in range(n)", "let p = add(first, mul(i, 3));"
                 "let header = cell(p); let address = getn(p, 1); let tail = getn(p, 2)",
                 "if status != 0 { status } else { if (header & 255) == 10",
                 "replay_capture(d, header, address, tail)", "if transfer_kind(header & 255)",
                 "helper_transfer(d, args, header, address, tail)", "fixed_write(d, args, header, address, tail, 0)",
                 "if outcome == 0 && (cell(row) & 256) != 0 { uncertain_write();"
                 "if (cell(row) & 512) != 0 { unknown_capture(true) } }")
        s.expect("uncertain_write", f"if cell(1718797) != 0 {{ set({flags}, cell({flags}) | 3); set({unknown}, 1) }}")
        loans = m.regions["loan spans"].start // CELL
        count = m.regions["live loan count"].start // CELL
        span = m.regions["current loan fact"].start // CELL
        s.expect("unresolved_overlap", "if cell(1718797) == 0 { false }", f"let unknown = cell({unknown}) != 0",
                 "unknown_loan(d, args)")
        s.expect("unknown_loan", f"fold i in range(cell({count}))", f"getn({loans}, i) == {WORKSPACE + 1}",
                 f"digits % 10 == 9 && (view == 0 || view == {WORKSPACE + 1})")
        s.expect("begin_loan", f"if cell(1718797) != 0 && cell({span}) == 0 && (cell(1718785) & cell({self.root + 12})) == 0"
                 f"{{ set({span}, {WORKSPACE + 1}) }}; if cell({span}) == {1 << 31} {{ set({span}, 0) }}")

        # Bit 31 denotes a pointer only with a nonzero formal. Otherwise
        # it is the empty-view sentinel and must never be dereferenced.
        pointer = f"if (view & {1 << 31}) != 0 && slice_parameter(view) != 0"
        s.expect("window_span", pointer + " { cell(view / 4294967296) } else { view }")
        s.expect("window_minimum", pointer + " { getn(view / 4294967296, 1) }",
                 "add(view / 4294967296, view & 67108863)")
        s.expect("narrow_span", "store_window(parent, start, count, add(start, count))")
        s.expect("store_window", "window_span(parent)", "let param = slice_parameter(base)",
                 f"if minimum > {WORKSPACE} || (length != 0 && minimum > length)",
                 "let span = mul(offset, 4294967296) | mul(param, 67108864) | count",
                 "let limit = if length == 0 { minimum } else { window_minimum(parent) }",
                 "if param == 0 || limit == add(offset, count) { span }",
                 f"let p = sub(cell(1718799), 2); if p < cell({next_store}) {{ 0 }} else {{"
                 "set(1718799, p); set(p, span); put(p, 1, limit);"
                 f"mul(p, 4294967296) | mul(param, 67108864) | {1 << 31}")
        s.expect("fixed_write", "let param = slice_parameter(original)",
                 "let saved = if param == 0 { original } else { alias_view(args, original) }")
        s.expect("alias_view", "let span = window_span(view)",
                 "alias_window(getn(args, sub(param, 1)), span / 4294967296, span & 67108863, window_minimum(view))")
        s.expect("alias_window", "if p == 0 { store_window(parent, start, count, minimum) }")

    def paired_stores(self, span):
        s = self.source
        pairs = self.root + 9
        formals = self.root + 12
        # Rows 1..15 leave exactly 64 spare bits above the triangular
        # masks. Row zero is the kind byte and cannot participate.
        s.expect("pair_facts", "fold k in range(15) with bits = append",
                 "let i = if append == 0 { sub(15, k) } else { add(k, 1) }",
                 "let p = add(base, pair_row(i))", "let scale = mul(pair_scale(i), origin_bit(i))",
                 "let radix = origin_bit(sub(if i < 8 { 8 } else { 16 }, i))", "let mask = sub(radix, 1)",
                 "mul(bits, radix) | ((cell(p) / scale) & mask)", "set(p, cell(p) | mul(bits & mask, scale))",
                 "bits / radix")
        s.expect("remember_pair", f"let readers = read_roots & cell({formals})", f"let writers = write_roots & cell({formals})",
                 "let delta = index & 4294967295", f"delta < {WORKSPACE}",
                 "let key = 1 | mul(delta, 2) | mul(index / 4294967296, 67108864)",
                 f"if (cell({pairs}) & 512) == 0 || (pair_facts({pairs}, 0) & 4294967295) == key",
                 f"pair_facts({pairs}, key | mul(readers, 4294967296) | mul(writers, 281474976710656))")
        s.expect("argument", "if cell(1718788) != 0 && f(14) >= cell(1718788) { let row = loan_pairs(f(14))",
                 "if (cell(row) & 767) == 512 { pair_argument(row, n, t) }",
                 "let ref = mul(add(n, 1), 4294967296)", "if double_store(row) {"
                 "if store_view(cell(row)) == ref { save(8, cell(1718785)) };"
                 "if store_view(getn(row, 2)) == ref { save(5, cell(1718785)) }",
                 "if (cell(row) & 255) == 4 && getn(row, 2) == ref",
                 "save(8, cell(1718785))", f"if n == 1 && (cell(1718786) & cell({formals})) != 0",
                 "save(8, store_operand(t))")
        s.expect("helper_write", "remember_pair(cell(1718786), cell(call_loans()), f(8))")
        s.expect("fixed_write", "remember_pair(cell(1718786), roots, dest)")
        # A marked argument can pack a one-based local root (1..64)
        # above a 57-bit span. Other arguments keep their full masks.
        s.expect("pair_argument", "if n == 0 { save(5, 0); save(8, pair_facts(row, 0)) }",
                 f"let fact = cell({span})", "let roots = cell(1718785)",
                 "if t == 1 && ((f(8) / 67108864) & 31) == add(n, 1)", "put(argument_origins(), n, store_operand(t))",
                 "field_span(fact) != 0 && (roots & sub(roots, 1)) == 0",
                 "let root = if roots == 0 { 0 } else { add(bit_index(roots), 1) }",
                 f"put(argument_origins(), n, field_span(fact) | mul(root, {1 << 57}))", "save(5, f(5) | origin_bit(n))")
        s.expect("pair_origin", "if (packed & origin_bit(i)) == 0 { value }", f"let root = value / {1 << 57}",
                 "if root == 0 { 0 } else { origin_bit(sub(root, 1)) }")
        s.expect("pair_write", "let facts = f(8)", "let readers = (facts / 4294967296) & 65535",
                 "let writers = facts / 281474976710656",
                 f"store_address(args, ((facts / 2) & {WORKSPACE - 1}) | mul((facts / 67108864) & 31, 4294967296))",
                 "let packed = f(5)", "fold i in range(f(4))", "let out = getn(args, i)", "fold j in range(f(4))",
                 "getn(pairs, pair_row(hi)) & mul(pair_scale(hi), origin_bit(lo))", "let view = getn(args, j)",
                 "remember_pair(pair_origin(view, packed, j), pair_origin(out, packed, i), index)")

    def strict_tables(self, m, frames):
        s = self.source
        # The first nonempty summary forces ordering before any row is
        # published. The graph tables can then be reused for strict checks.
        s.expect("register", f"must(cell(6) < {self.functions},", "let id = cell(6)", "let p = fnbase(id)",
                 "put_cell(wrap_add(p, 6), cell(head))", "put_cell(6, wrap_add(id, 1))")
        s.expect("order_functions", "let prefix = cell(6)", "index_functions(first, limit)",
                 "visit_functions(prefix, n, false)", "set(6, prefix)")
        s.expect("finish_body", "if cell(1718784) != 0 && (f(9) | f(10) | f(11)) == 0 && f(13) != 0 && f(13) != 255 {"
                 "let next = add(argument_origins(), 3); if cell(next) == 0 || cell(next) == 255 {"
                 "save(9, f(13)); save(10, f(14)); save(11, f(15)) } else {"
                 "save(9, store_header(f(13) | 64, f(15)));"
                 "save(10, store_lane(f(14)) | mul(store_lane(getn(next, 1)), 4294967296));"
                 "save(11, store_header(cell(next), getn(next, 2))) } };"
                 "if cell(1718784) != 0 && (f(9) | f(10) | f(11)) == 0 && cell(argument_origins()) != 0 {"
                 "for i in range(3) { save(add(9, i), getn(argument_origins(), i)) } }",
                 "if cell(9) != ret { reject_body(", "if integer_type(ret) && !fits_bounds(",
                 "if cell(1718803) != 0 { reject_body(",
                 "if cell(1718784) != 0 && cell(96) == 0 && (f(9) | f(10) | f(11)) != 0 {",
                 "request_order() } else {",
                 "if cell(1718784) != 0 && (cell(1718788) != 0 || (f(9) | f(10) | f(11)) != 0) {",
                 "let d = fnbase(cell(6))", "if cell(1718788) == 0 { set(1718788, d) }",
                 "let pairs = loan_pairs(d)", "for i in range(3) { put(pairs, i, f(add(9, i))) }", "register(")
        s.expect("request_order", "if cell(96) == 0 { set(96, 1)", "set(8, 0)")
        s.expect("declarations", "if cell(96) == 1 { set(96, 2)", "order_functions(cursor(), limit)",
                 "for i in range(cell(94))")
        s.expect("header", f"must(cell(6) < {self.functions},", "set(7, 0)", "while cell(7) < 16 &&",
                 "let n = cell(7)", "put_cell(8, root)", "put_cell(root, 40)",
                 "if cell(1718784) != 0 { put(root, 9, 0); put(root, 10, 0); put(root, 11, 0);"
                 "put(root, 12, sub(origin_bit(n), 1)); put(root, 13, 0) }",
                 "if cell(1718784) != 0 { set(argument_origins(), 0); put(argument_origins(), 3, 0) }",
                 "prologue()", "block(ret)")
        s.expect("loan_conflict", f"let formals = cell({self.root + 12})",
                 "let earlier = (if (a & bit) != 0 { b } else { a }) & sub(bit, 1)",
                 "if (bit & formals) != 0", f"let row = add({self.root + 9}, pair_row(i))",
                 "set(row, cell(row) | mul(earlier, pair_scale(i)))")
        s.expect("pair_row", "if i < 8 { 0 } else { sub(i / 4, 1) }")
        s.expect("pair_scale", "origin_bit(if i < 8 { mul(i, 8) } else { mul(i % 4, 16) })")
        span = m.regions["current loan fact"].start // CELL
        count = m.regions["live loan count"].start // CELL
        # Calls and branches use distinct continuations. In a call the
        # builtin prefix ends before the first published user summary.
        s.expect("expr", "let p = enter(1)")
        s.expect("begin_call", "let d = if record_type == 0 && callback == 0 { find_fn(t, false) } else { 0 }",
                 "put_cell(wrap_add(p, 4), 0)", "put_cell(wrap_add(p, 14), d)",
                 "if cell(1718784) != 0 { let loans = call_loans(); set(loans, 0);"
                 "put(loans, 1, 0); put(loans, 2, 0) }",
                 "put_cell(p, 6)", "expr(1, 0)")
        s.expect("argument", "let n = cell(wrap_add(p, 4))", "if n >= 16 ||", "argument_error(",
                 "if record_type != 0 { constructor_argument() } else {",
                 "if cell(1718788) != 0 && f(14) >= cell(1718788) {"
                 "let tag = cell(loan_pairs(f(14))) & 255;"
                 "put(argument_origins(), n, if (tag >= 5 && tag <= 10) || tag == 130 { transfer_operand(t) } else {"
                 "if tag != 0 { store_operand(t) } else { cell(1718785) } }) }",
                 "if cell(1718784) != 0 && f(14) != 0 && f(14) < fnbase(cell(29)) {"
                 "let kind = if (getn(f(14), 4) & 1) != 0 { store_kind(f(2)) } else { 0 };"
                 'if transfer_kind(kind) || is_at(f(2), "") { put(argument_origins(), n, transfer_operand(t)) } else {'
                 "if cell(store_slot()) == 0 && kind != 0 { put(argument_origins(), n, store_operand(t)) } else {"
                 f"if cell({count}) != 0 || getn(f(14), 3) == 6 {{ put(argument_origins(), n, span_operand(t)) }} }} }}",
                 "put_cell(wrap_add(p, 4), wrap_add(n, 1))", "if more_arguments()",
                 "put_cell(wrap_add(p, 6), cell(5))", "expr(1, 0)")
        s.expect("argument_error", "stop(message, at)")
        s.expect("invoke", "let function = f(14)", "if function != 0 { invoke_known(function) }")
        s.expect("invoke_known", "if (slots & 255) != f(4)", "if getn(d, 2) != f(3) { check_borrow_arguments(d, at) }",
                 "let caps = getn(d, 4)", "if cell(1718784) != 0 && conflicting_parameters(d)",
                 f"if cell({count}) != 0 && d < fnbase(cell(29)) && (caps & 1) != 0 &&"
                 "f(4) >= 2 && overlapping_write(f(2))",
                 "if cell(1718784) != 0 && (caps & 1) != 0 && helper_write(d)", "emit_known(d, slots, at)")
        s.expect("emit_known", "result_type(", "if cell(1718784) != 0 && carries_slice(cell(9))",
                 "if ret == 6 && d < fnbase(cell(29)) { alias_result(6, slice_span(f(2))) }")
        for fn in ("slice_span", "overlapping_write"):
            s.expect(fn, "let args = argument_origins()", "let a = cell(args)", "let b = getn(args, 1)",
                     "getn(args, 2)")
        s.expect("save_bounds", f"if cell(1718784) != 0 && cell(9) == 6 {{ set(argument_origins(), cell({span})) }}",
                 "save(13, cell(1718785))")
        s.expect("merge_bounds", f"if cell(9) == 6 && cell({span}) != 0 && cell({span}) != cell(argument_origins())"
                 f"{{ set({span}, 0) }}", "cell(1718785) | f(13)")
        s.expect("conflicting_parameters", "if cell(1718788) == 0 || d < cell(1718788)",
                 "let pairs = loan_pairs(d)",
                 "if (cell(pairs) & 255) != 0 || (cell(pairs) | getn(pairs, 1) | getn(pairs, 2)) == 0 { false }",
                 "let args = argument_origins()", "let packed = if (cell(pairs) & 512) != 0 { f(5) } else { 0 }",
                 "fold i in range(f(4))", "getn(pairs, pair_row(i)) & mul(sub(origin_bit(i), 1), scale)",
                 "fold j in range(i)", "pair_origin(getn(args, j), packed, j)", "pair_origin(getn(args, i), packed, i)")
        # The root holds store candidates, byte facts and capture summaries.
        # Other continuations own 16 operands or eight temporary field pairs.
        s.expect("compile", "sim_hooks()", "sim_bindings(cursor())", "set(1718788, 0)", "declarations(false)")
        pairs = s.number("loan_pairs", "add(#, mul(sub(d, fnbase(0)) / 7, 3))")
        m.cells("strict template decoder", self.scratch, self.strict_capacity, "strict")
        m.cells("argument origins", self.origins, frames * 16, "strict")
        self.extended_stores(m)
        m.cells("loan pairs", pairs, self.functions * 3, "strict")
        self.store_summaries(self.origins)
        self.paired_stores(span)
        self.field_scratch(span)
        self.byte_facts(span)
        self.capture_state(m.regions["call loans"].start // CELL, span)

    def scratch_tables(self, m, single, frames):
        s = self.source
        arena = m.cells("template decoder", self.scratch, self.capacity, "emit")
        scratch = []
        if not single or m.target == "ocheck+olsp":
            self.strict_tables(m, frames)
            scratch.extend(["strict template decoder", "argument origins", "extended store state",
                            "store and window arena", "loan pairs"])
        if not single:
            depth = s.number("module_delimiter", "require(depth < #,")
            stack = s.number("module_delimiter", "put(#, depth, index)")
            s.expect("module_delimiter", f"getn({stack}, sub(depth, 1))")
            s.expect("finish_module", f"getn({stack}, sub(depth, 1))")
            m.cells("module delimiters", stack, depth, "load")
        words = (self.tokens + 63) // 64
        s.expect("chain_parenthesis", f"add({self.scratch}, cell(93) / 64)",
                 f"add({self.scratch}, cell(93) / 64)")
        s.expect("call_dependency", f"getn({self.scratch}, wrap_sub(cell(93), 1) / 64)")
        m.cells("chain bits", self.scratch, words, "order")
        initials = s.number("discover_header", "put_cell(wrap_add(#, token_byte(name, 0)), 1)")
        s.expect("index_functions", f"range(256) {{ put({initials}, i, 0)")
        s.expect("visit_functions", f"cell(wrap_add({initials}, ch))")
        m.cells("pending name initials", initials, 256, "order")
        receivers = s.number("index_callbacks", "put(#, token_byte(cell(d), 0), 1)")
        s.expect("index_callbacks", f"range(256) {{ put({receivers}, i, 0)",
                 f"put({receivers}, token_byte(cell(d), 0), 1)", "mark_callback_edges(fnbase(add(prefix, i)))")
        s.expect("mark_callback_edges", "possible_receiver(wrap_sub(t, 1))", "scan_callback_scopes(d, start, length)")
        s.expect("possible_receiver", f"cell(wrap_add({receivers}, packed_get(entry / 67108864)))")
        m.cells("callback receiver initials", receivers, 256, "order")
        masks = s.number("index_callbacks", "let row = add(#, id)")
        s.expect("callback_mask", f"getn({masks}, sub(d, fnbase(0)) / 7)")
        m.cells("callback masks", masks, self.functions, "order")
        bits = s.number("scan_callback_scopes", "let row = add(#, name / 64)")
        s.expect("index_callbacks", f"range(add(cell(4), 63) / 64) {{ put({bits}, i, 0)")
        s.expect("call_dependency", f"getn({bits}, t / 64)")
        s.expect("cycle_kind", f"getn({bits}, t / 64)")
        m.cells("callback bits", bits, words, "order")
        depth = s.number("graph_scope", "require(cell(127) < #,")
        s.expect("graph_scope", "inc(127)")
        scratch.extend(["chain bits", "pending name initials", "callback receiver initials",
                        "callback masks", "callback bits"])
        for name, writer, value, reader, expression in [
            ("delimiter", "graph_scope", "mask", "scan_callback_scopes", "add({}, cell(127))"),
            ("statement", "graph_scope", "first", "graph_close", "getn({}, cell(127))"),
            ("local count", "graph_scope", "cell(7)", "graph_close", "getn({}, cell(127))"),
            ("index", "graph_pending", "index", "scan_callback_scopes", "getn({}, cell(127))"),
            ("accumulator", "graph_pending", "accum", "scan_callback_scopes", "getn({}, cell(127))"),
        ]:
            stack = s.number(writer, f"put(#, cell(127), {value})")
            s.expect(reader, expression.format(stack))
            if name == "delimiter":
                s.expect("scan_callback_scopes", f"set({stack}, 0)")
            if name == "statement":
                s.expect("scan_callback_scopes", f"set({stack}, start)", f"getn({stack}, cell(127))")
            scratch.append(f"callback {name} stack")
            m.cells(scratch[-1], stack, depth + 1, "order")
        if not single:
            scratch.append("module delimiters")
        for name in scratch:
            area = m.regions[name]
            require(arena.start <= area.start and area.end <= arena.end,
                    f"{area} outside scratch {arena}")
