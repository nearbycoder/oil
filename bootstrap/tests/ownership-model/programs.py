"""Executable Oil witnesses and differential traces for SAFE-1.

Each Case pairs a standalone Oil program (with @ marking valid strict-rejection
sites on overlapping probes) with an independent WorkspaceModel simulation.
"""
from dataclasses import dataclass
import random
from textwrap import indent

from model import (
    Err,
    INITIAL_WINDOW,
    Ok,
    WINDOW,
    WORD_BYTES,
    WORD_U64,
    WorkspaceModel,
)

OVERLAP = "write overlaps borrowed slice"
LOAN = range(14, 18)  # OPQR, spanning cells 1 and 2
SEED = 20260301

PRELUDE = """fn value(r: result) -> u64 needs { native } {
    match r {
        ok(n) { n }
        err(e) { let ignored = fault("unexpected failure", e); 0 }
    }
}

fn err_code(r: result) -> u64 needs { native } {
    match r {
        ok(n) { let ignored = fault("expected failure", n); 0 }
        err(e) { e }
    }
}

fn sample(borrow s: slice) -> unit needs { native, stdout } {
    for i in range(slice_len(s)) { let sent = emit_byte(value(slice_get(s, i))); }
}
"""


@dataclass(frozen=True)
class Case:
    name: str
    family: str
    marked: str
    simulate: object
    expected_mutation: bool
    stdin: bytes = b""
    use_regions: bool = False
    required: str = ""

    def run_model(self):
        m = WorkspaceModel(stdin=self.stdin)
        self.simulate(m)
        assert not m.active_loans, (self.name, "unclosed model loan")
        overlapped = any(rec.overlaps for rec in m.completed_loans)
        mutated = any(rec.mutated for rec in m.completed_loans)
        before = m.completed_loans[0].before if m.completed_loans else b""
        after = m.completed_loans[0].after if m.completed_loans else b""
        if self.expected_mutation:
            assert overlapped and mutated, (self.name, overlapped, mutated, before, after)
        else:
            assert not overlapped and not mutated, (self.name, overlapped, mutated, before, after)
        return bytes(m.stdout), overlapped, mutated, before, after


def _wrap_program(body, *, decls="", helpers="", stdin=False):
    needs = "native, stdout, stdin" if stdin else "native, stdout"
    init = f"for i in range({WINDOW}) {{ let init = packed_set(i, wrap_add(65, i % 26)); }};"
    parts = []
    if decls.strip():
        parts.append(decls.strip())
    parts.append(PRELUDE.strip())
    if helpers.strip():
        parts.append(helpers.strip())
    full_body = f"{init}\n{body.strip()}\nif value(packed_write(0, {WINDOW})) != {WINDOW} {{ process_exit(5) }}"
    parts.append(f"fn main() -> unit needs {{ {needs} }} {{\n{indent(full_body, '    ')}\n}}")
    return "\n\n".join(parts) + "\n"


def _loan_program(action_code, *, decls="", helpers="", setup="", post="",
                  loan=LOAN, stdin=False):
    lines = []
    if setup.strip():
        lines.append(setup.strip())
    lines.extend([
        f"borrow view = packed_slice({loan.start}, {len(loan)});",
        f"if !slice_valid(view) || slice_len(view) != {len(loan)} {{ process_exit(3) }};",
        "sample(view);",
        action_code.strip(),
        "sample(view);",
    ])
    if post.strip():
        lines.append(post.strip())
    return _wrap_program("\n".join(lines), decls=decls, helpers=helpers, stdin=stdin)


def _sim_loan(action_fn, *, setup_fn=None, post_fn=None, loan=LOAN):
    def run(m):
        if setup_fn is not None:
            setup_fn(m)
        rec = m.begin_loan(loan.start, len(loan))
        m.sample_loan(rec)
        action_fn(m)
        m.sample_loan(rec)
        m.end_loan(rec)
        if post_fn is not None:
            post_fn(m)
        m.packed_write(0, WINDOW)
    return run


# =====================================================================
# Family 1: Three or more writes through helpers & multiple captures
# =====================================================================

def _three_cases():
    # 0.2 regression guards: 1st and 2nd stores in a 3-store helper must stay rejected.
    h_pos1 = """fn edit(p: u64) -> u64 needs { native } {
    let a = packed_set(p, 33);
    let b = packed_set(0, 34);
    packed_set(1, 35)
}"""
    yield Case(
        "three.pos1-hit", "three",
        _loan_program("let n = @edit(14);\nif n != 35 { process_exit(4) };", helpers=h_pos1),
        _sim_loan(lambda m: (m.packed_set(14, 33), m.packed_set(0, 34), m.packed_set(1, 35))),
        expected_mutation=True, required=OVERLAP,
    )

    h_pos2 = """fn edit(p: u64) -> u64 needs { native } {
    let a = packed_set(0, 33);
    let b = packed_set(p, 34);
    packed_set(1, 35)
}"""
    yield Case(
        "three.pos2-hit", "three",
        _loan_program("let n = @edit(14);\nif n != 35 { process_exit(4) };", helpers=h_pos2),
        _sim_loan(lambda m: (m.packed_set(0, 33), m.packed_set(14, 34), m.packed_set(1, 35))),
        expected_mutation=True, required=OVERLAP,
    )

    # 3rd store: packed_set sweeping boundary offsets 13 (disjoint), 14, 17, 18 (disjoint).
    for pos, mut in ((13, False), (14, True), (17, True), (18, False)):
        at = "@" if mut else ""
        h = f"""fn edit(p: u64) -> u64 needs {{ native }} {{
    let a = packed_set(0, 33);
    let b = packed_set(1, 34);
    {at}packed_set(p, 35)
}}"""
        yield Case(
            f"three.flat-set-{pos}", "three",
            _loan_program(f"let n = {at}edit({pos});\nif n != 35 {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, p=pos: (m.packed_set(0, 33), m.packed_set(1, 34), m.packed_set(p, 35))),
            expected_mutation=mut,
        )

    # 3rd store: packed_put_word sweeping boundaries 6 (disjoint), 7 (hit 14), 17 (hit 17), 18 (disjoint).
    for pos, mut in ((6, False), (7, True), (17, True), (18, False)):
        at = "@" if mut else ""
        h = f"""fn edit(p: u64) -> u64 needs {{ native }} {{
    let a = packed_set(0, 33);
    let b = packed_set(1, 34);
    {at}packed_put_word(p, {WORD_U64})
}}"""
        yield Case(
            f"three.flat-word-{pos}", "three",
            _loan_program(f"let n = {at}edit({pos});\nif n != {WORD_U64} {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, p=pos: (m.packed_set(0, 33), m.packed_set(1, 34), m.packed_put_word(p, WORD_U64))),
            expected_mutation=mut,
        )

    # 3rd store: put_cell cell 2 (bytes 16..23 -> hits 16..17) vs cell 3 (bytes 24..31 -> disjoint).
    for cell_idx, mut in ((2, True), (3, False)):
        at = "@" if mut else ""
        h = f"""fn edit(c: u64) -> u64 needs {{ native }} {{
    let a = packed_set(0, 33);
    let b = packed_set(1, 34);
    {at}put_cell(c, {WORD_U64})
}}"""
        yield Case(
            f"three.flat-cell-{cell_idx}", "three",
            _loan_program(f"let n = {at}edit({cell_idx});\nif n != {WORD_U64} {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, c=cell_idx: (m.packed_set(0, 33), m.packed_set(1, 34), m.put_cell(c, WORD_U64))),
            expected_mutation=mut,
        )

    # 3rd store: slice_put through parameter overlapping vs disjoint.
    for start, mut in ((14, True), (18, False)):
        at = "@" if mut else ""
        h = f"""fn edit(s: slice) -> result needs {{ native }} {{
    let a = packed_set(0, 33);
    let b = packed_set(1, 34);
    {at}slice_put(s, 0, 35)
}}"""
        yield Case(
            f"three.flat-slice-{start}", "three",
            _loan_program(f"let n = value({at}edit(packed_slice({start}, 4)));\nif n != 35 {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, st=start: (m.packed_set(0, 33), m.packed_set(1, 34), m.slice_put(st, 4, 0, 35))),
            expected_mutation=mut,
        )

    # 3rd store: packed_copy after two packed_set writes (hit vs zero-length noop).
    h_copy = """fn edit(dst: u64, n: u64) -> u64 needs { native } {
    let a = packed_set(0, 33);
    let b = packed_set(1, 34);
    @packed_copy(dst, 32, n)
}"""
    yield Case(
        "three.flat-copy-14", "three",
        _loan_program("let n = @edit(14, 2);\nif n != 2 { process_exit(4) };", helpers=h_copy),
        _sim_loan(lambda m: (m.packed_set(0, 33), m.packed_set(1, 34), m.packed_copy(14, 32, 2))),
        expected_mutation=True,
    )
    yield Case(
        "three.noop-copy-zero", "three",
        _loan_program("let n = edit(14, 0);\nif n != 0 { process_exit(4) };", helpers=h_copy.replace("@", "")),
        _sim_loan(lambda m: (m.packed_set(0, 33), m.packed_set(1, 34), m.packed_copy(14, 32, 0))),
        expected_mutation=False,
    )

    # 3rd store: failed OOB slice_put returns err(34) and writes nothing.
    h_oob = """fn edit(s: slice) -> result needs { native } {
    let a = packed_set(0, 33);
    let b = packed_set(1, 34);
    slice_put(s, 2, 35)
}"""
    yield Case(
        "three.noop-slice-oob", "three",
        _loan_program("let e = err_code(edit(packed_slice(14, 2)));\nif e != 34 { process_exit(4) };", helpers=h_oob),
        _sim_loan(lambda m: (m.packed_set(0, 33), m.packed_set(1, 34), assert_eq(m.slice_put(14, 2, 2, 35), Err(34)))),
        expected_mutation=False,
    )

    # 4-write nested chain: quad -> pair + pair (3rd overlaps, 4th overlaps, all disjoint).
    for label, c, d, mut in (("3rd", 14, 2, True), ("4th", 2, 17, True), ("disjoint", 2, 18, False)):
        at = "@" if mut else ""
        h = f"""fn pair(a: u64, b: u64) -> u64 needs {{ native }} {{
    let x = {at}packed_set(a, 33);
    {at}packed_set(b, 34)
}}
fn quad(c: u64, d: u64) -> u64 needs {{ native }} {{
    let first = pair(0, 1);
    {at}pair(c, d)
}}"""
        yield Case(
            f"three.chain-pair-{label}", "three",
            _loan_program(f"let n = {at}quad({c}, {d});\nif n != 34 {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, c=c, d=d: (m.packed_set(0, 33), m.packed_set(1, 34), m.packed_set(c, 33), m.packed_set(d, 34))),
            expected_mutation=mut,
        )

    # Reverse-order 3-level chain with composed wrap_add on the 3rd write.
    for pos, mut in ((14, True), (18, False)):
        at = "@" if mut else ""
        h = f"""fn relay(base: u64) -> u64 needs {{ native }} {{ {at}middle(wrap_add(base, 2)) }}
fn middle(base: u64) -> u64 needs {{ native }} {{ {at}store3(wrap_add(base, 1)) }}
fn store3(base: u64) -> u64 needs {{ native }} {{
    let a = packed_set(0, 33);
    let b = packed_set(1, 34);
    {at}packed_set(wrap_add(base, 3), 35)
}}"""
        yield Case(
            f"three.chain-offset-{pos}", "three",
            _loan_program(f"let n = {at}relay({pos - 6});\nif n != 35 {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, p=pos: (m.packed_set(0, 33), m.packed_set(1, 34), m.packed_set(p, 35))),
            expected_mutation=mut,
        )

    # Ended loan control: 3 writes hit [14, 18) only AFTER borrow scope ends.
    h_ended = """fn edit(p: u64) -> u64 needs { native } {
    let a = packed_set(0, 33);
    let b = packed_set(1, 34);
    packed_set(p, 35)
}"""
    yield Case(
        "three.ended-loan", "three",
        _wrap_program(
            """if true {
    borrow view = packed_slice(14, 4);
    sample(view);
};
let n = edit(14);
if n != 35 { process_exit(4) };""",
            helpers=h_ended,
        ),
        lambda m: (
            (rec := m.begin_loan(14, 4)),
            m.sample_loan(rec),
            m.end_loan(rec),
            m.packed_set(0, 33),
            m.packed_set(1, 34),
            m.packed_set(14, 35),
            m.packed_write(0, WINDOW),
        ),
        expected_mutation=False,
    )

    # Two helper-owned captures: 2nd capture commits to cell 2 (overlaps) vs cell 3 (disjoint).
    for c2, mut in ((2, True), (3, False)):
        at = "@" if mut else ""
        h = f"""fn cap2(c: u64) -> u64 needs {{ native, stdout }} {{
    let b1 = value(capture_begin(0, 1));
    write("!");
    let n1 = value(capture_end());
    let b2 = value(capture_begin(c, 1));
    write("#");
    value({at}capture_end())
}}"""
        def sim_cap2(m, cell=c2):
            assert m.capture_begin(0, 1) == Ok(0)
            m.write("!")
            assert m.capture_end() == Ok(1)
            assert m.capture_begin(cell, 1) == Ok(0)
            m.write("#")
            assert m.capture_end() == Ok(1)
        yield Case(
            f"three.capture-two-cell-{c2}", "three",
            _loan_program(f"let n = {at}cap2({c2});\nif n != 1 {{ process_exit(4) }};", helpers=h),
            _sim_loan(sim_cap2),
            expected_mutation=mut,
        )


# =====================================================================
# Family 2: Data-dependent / unknown lengths and dynamic bounds
# =====================================================================

def _dynamic_cases():
    # Dynamic packed_copy direct & helper (hit) + provably disjoint controls.
    setup_n = "let got = value(packed_read(60, 1));\nif got != 1 { process_exit(6) };\nlet n = packed_get(60) & 7;"
    def sim_read_n(m):
        assert m.packed_read(60, 1) == Ok(1)

    yield Case(
        "dynamic.copy-direct-hit", "dynamic",
        _loan_program("let copied = @packed_copy(12, 32, n);\nif copied != n { process_exit(4) };",
                      setup=setup_n, stdin=True),
        _sim_loan(lambda m: m.packed_copy(12, 32, m.packed_get(60) & 7), setup_fn=sim_read_n),
        expected_mutation=True, stdin=b"\x03",
    )

    h_cp = "fn copy_dyn(dst: u64, src: u64, n: u64) -> u64 needs { native } { @packed_copy(dst, src, n) }"
    yield Case(
        "dynamic.copy-helper-hit", "dynamic",
        _loan_program("let copied = @copy_dyn(12, 32, n);\nif copied != n { process_exit(4) };",
                      helpers=h_cp, setup=setup_n, stdin=True),
        _sim_loan(lambda m: m.packed_copy(12, 32, m.packed_get(60) & 7), setup_fn=sim_read_n),
        expected_mutation=True, stdin=b"\x04",
    )

    # Overlapping src/dst memmove with dynamic length.
    yield Case(
        "dynamic.copy-overlap-src", "dynamic",
        _loan_program("let copied = @packed_copy(13, 14, n);\nif copied != n { process_exit(4) };",
                      setup=setup_n, stdin=True),
        _sim_loan(lambda m: m.packed_copy(13, 14, m.packed_get(60) & 7), setup_fn=sim_read_n),
        expected_mutation=True, stdin=b"\x04",
    )

    # Provably disjoint dynamic copy above loan: [24, 24 + (x & 7)) <= [24, 31).
    yield Case(
        "dynamic.copy-disjoint-high", "dynamic",
        _loan_program("let copied = copy_dyn(24, 32, n);\nif copied != n { process_exit(4) };",
                      helpers=h_cp.replace("@", ""), setup=setup_n, stdin=True),
        _sim_loan(lambda m: m.packed_copy(24, 32, m.packed_get(60) & 7), setup_fn=sim_read_n),
        expected_mutation=False, stdin=b"\x05",
    )

    # Explicitly range-guarded dynamic copy below loan: n <= 2 => [12, 14).
    yield Case(
        "dynamic.copy-guarded-low", "dynamic",
        _loan_program("let copied = if n <= 2 { packed_copy(12, 32, n) } else { 0 };\nif copied != 2 { process_exit(4) };",
                      setup=setup_n, stdin=True),
        _sim_loan(lambda m: m.packed_copy(12, 32, m.packed_get(60) & 7) if (m.packed_get(60) & 7) <= 2 else 0,
                  setup_fn=sim_read_n),
        expected_mutation=False, stdin=b"\x02",
    )

    # Dynamic packed_read count (direct hit, helper hit, disjoint control).
    yield Case(
        "dynamic.read-direct-hit", "dynamic",
        _loan_program("let got2 = value(@packed_read(12, n));\nif got2 != n { process_exit(4) };",
                      setup=setup_n, stdin=True),
        _sim_loan(lambda m: assert_eq(m.packed_read(12, m.packed_get(60) & 7), Ok(4)), setup_fn=sim_read_n),
        expected_mutation=True, stdin=b"\x04WXYZ",
    )
    h_rd = "fn read_dyn(dst: u64, n: u64) -> result needs { native, stdin } { @packed_read(dst, n) }"
    yield Case(
        "dynamic.read-helper-hit", "dynamic",
        _loan_program("let got2 = value(@read_dyn(12, n));\nif got2 != n { process_exit(4) };",
                      helpers=h_rd, setup=setup_n, stdin=True),
        _sim_loan(lambda m: assert_eq(m.packed_read(12, m.packed_get(60) & 7), Ok(3)), setup_fn=sim_read_n),
        expected_mutation=True, stdin=b"\x03XYZ",
    )
    yield Case(
        "dynamic.read-disjoint-high", "dynamic",
        _loan_program("let got2 = value(read_dyn(24, packed_get(60) & 3));\nif got2 != 3 { process_exit(4) };",
                      helpers=h_rd.replace("@", ""), setup=setup_n, stdin=True),
        _sim_loan(lambda m: assert_eq(m.packed_read(24, m.packed_get(60) & 3), Ok(3)), setup_fn=sim_read_n),
        expected_mutation=False, stdin=b"\x03XYZ",
    )

    # Dynamic packed_remove count (direct hit, helper hit, disjoint control).
    setup_rm = (
        "for i in range(256) { let z = packed_set(wrap_add(64, i), 0); };\n"
        f"let mark = packed_set({64 + INITIAL_WINDOW[12]}, 1);\n"
        f"let mark2 = packed_set({64 + INITIAL_WINDOW[24]}, 1);\n"
        + setup_n
    )
    def sim_setup_rm(m):
        m.packed_set(64 + INITIAL_WINDOW[12], 1)
        m.packed_set(64 + INITIAL_WINDOW[24], 1)
        assert m.packed_read(60, 1) == Ok(1)

    yield Case(
        "dynamic.remove-direct-hit", "dynamic",
        _loan_program("let kept = @packed_remove(12, n, 64);\nif kept != 4 { process_exit(4) };",
                      setup=setup_rm, stdin=True),
        _sim_loan(lambda m: assert_eq(m.packed_remove(12, m.packed_get(60) & 7, 64), 4), setup_fn=sim_setup_rm),
        expected_mutation=True, stdin=b"\x05",
    )
    h_rm = "fn remove_dyn(start: u64, n: u64) -> u64 needs { native } { @packed_remove(start, n, 64) }"
    yield Case(
        "dynamic.remove-helper-hit", "dynamic",
        _loan_program("let kept = @remove_dyn(12, n);\nif kept != 4 { process_exit(4) };",
                      helpers=h_rm, setup=setup_rm, stdin=True),
        _sim_loan(lambda m: assert_eq(m.packed_remove(12, m.packed_get(60) & 7, 64), 4), setup_fn=sim_setup_rm),
        expected_mutation=True, stdin=b"\x05",
    )
    yield Case(
        "dynamic.remove-disjoint-high", "dynamic",
        _loan_program("let kept = remove_dyn(24, wrap_add(packed_get(60) & 3, 2));\nif kept != 4 { process_exit(4) };",
                      helpers=h_rm.replace("@", ""), setup=setup_rm, stdin=True),
        _sim_loan(lambda m: assert_eq(m.packed_remove(24, (m.packed_get(60) & 3) + 2, 64), 4), setup_fn=sim_setup_rm),
        expected_mutation=False, stdin=b"\x03",
    )

    # Dynamic bytes_to_cells destination cell (hit cell 2 vs disjoint cells 3..4).
    yield Case(
        "dynamic.cells-dest-hit", "dynamic",
        _loan_program('let c = packed_get(60) & 3;\nlet wrote = value(@bytes_to_cells("!", c, 1));\nif wrote != 1 { process_exit(4) };',
                      setup=setup_n, stdin=True),
        _sim_loan(lambda m: assert_eq(m.bytes_to_cells(b"!", m.packed_get(60) & 3, 1), Ok(1)), setup_fn=sim_read_n),
        expected_mutation=True, stdin=b"\x02",
    )
    yield Case(
        "dynamic.cells-disjoint-high", "dynamic",
        _loan_program('let c = wrap_add(3, packed_get(60) & 1);\nlet wrote = value(bytes_to_cells("!", c, 1));\nif wrote != 1 { process_exit(4) };',
                      setup=setup_n, stdin=True),
        _sim_loan(lambda m: assert_eq(m.bytes_to_cells(b"!", 3 + (m.packed_get(60) & 1), 1), Ok(1)), setup_fn=sim_read_n),
        expected_mutation=False, stdin=b"\x01",
    )

    # Dynamic capture destination cell & stdin-driven output loop (direct, helper, disjoint control).
    def sim_cap_dest(m):
        c = m.packed_get(60) & 3
        assert m.capture_begin(c, 1) == Ok(0)
        m.write("!")
        assert m.capture_end() == Ok(1)
    yield Case(
        "dynamic.capture-dest-hit", "dynamic",
        _loan_program('let c = packed_get(60) & 3;\nlet b = value(@capture_begin(c, 1));\nwrite("!");\nlet m = value(@capture_end());\nif m != 1 { process_exit(4) };',
                      setup=setup_n, stdin=True),
        _sim_loan(sim_cap_dest, setup_fn=sim_read_n),
        expected_mutation=True, stdin=b"\x02",
    )

    def sim_cap_loop(m):
        cnt = m.packed_get(60) & 3
        assert m.capture_begin(1, 3) == Ok(0)
        for _ in range(cnt):
            m.write("!")
        assert m.capture_end() == Ok(cnt)
    yield Case(
        "dynamic.capture-loop-hit", "dynamic",
        _loan_program('let cnt = packed_get(60) & 3;\nlet b = value(capture_begin(1, 3));\nfor i in range(cnt) { write("!"); };\nlet m = value(@capture_end());\nif m != cnt { process_exit(4) };',
                      setup=setup_n, stdin=True),
        _sim_loan(sim_cap_loop, setup_fn=sim_read_n),
        expected_mutation=True, stdin=b"\x02",
    )

    h_cap_loop = """fn emit_n(cnt: u64) -> u64 needs { native, stdout } {
    let b = value(capture_begin(1, 3));
    for i in range(cnt) { write("!"); };
    value(@capture_end())
}"""
    yield Case(
        "dynamic.capture-helper-loop", "dynamic",
        _loan_program("let cnt = packed_get(60) & 3;\nlet m = @emit_n(cnt);\nif m != cnt { process_exit(4) };",
                      helpers=h_cap_loop, setup=setup_n, stdin=True),
        _sim_loan(sim_cap_loop, setup_fn=sim_read_n),
        expected_mutation=True, stdin=b"\x02",
    )

    def sim_cap_disjoint(m):
        c = 3 + (m.packed_get(60) & 1)
        cnt = m.packed_get(60) & 1
        assert m.capture_begin(c, 2) == Ok(0)
        for _ in range(cnt):
            m.write("!")
        assert m.capture_end() == Ok(cnt)
    yield Case(
        "dynamic.capture-disjoint-high", "dynamic",
        _loan_program('let c = wrap_add(3, packed_get(60) & 1);\nlet cnt = packed_get(60) & 1;\nlet b = value(capture_begin(c, 2));\nfor i in range(cnt) { write("!"); };\nlet m = value(capture_end());\nif m != cnt { process_exit(4) };',
                      setup=setup_n, stdin=True),
        _sim_loan(sim_cap_disjoint, setup_fn=sim_read_n),
        expected_mutation=False, stdin=b"\x01",
    )

    # Branch-selected data-dependent length from stdin.
    yield Case(
        "dynamic.branch-len-hit", "dynamic",
        _loan_program("let sz = if packed_get(60) > 0 { 4 } else { 1 };\nlet copied = @packed_copy(12, 32, sz);\nif copied != 4 { process_exit(4) };",
                      setup=setup_n, stdin=True),
        _sim_loan(lambda m: m.packed_copy(12, 32, 4 if m.packed_get(60) > 0 else 1), setup_fn=sim_read_n),
        expected_mutation=True, stdin=b"\x01",
    )


# =====================================================================
# Family 3: Forwarded aliases (subslice, branch, record, enum, fold, defer)
# =====================================================================

def _alias_cases():
    # Subslice alias derived inside leaf helper (14 hit, 17 hit, 18 disjoint).
    for base, mut in ((13, True), (16, True), (17, False)):
        at = "@" if mut else ""
        h = f"""fn leaf(s: slice) -> result needs {{ native }} {{
    let a = subslice(s, 1, 2);
    {at}slice_put(a, 0, 35)
}}
fn relay(s: slice) -> result needs {{ native }} {{ {at}leaf(s) }}"""
        yield Case(
            f"alias.subslice-hop-{base + 1}", "alias",
            _loan_program(f"let n = value({at}relay(packed_slice({base}, 4)));\nif n != 35 {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, b=base: assert_eq(m.slice_put(b + 1, 2, 0, 35), Ok(35))),
            expected_mutation=mut,
        )

    # Two-level nested subslice narrowing across two helpers.
    for base, mut in ((11, True), (15, False)):
        at = "@" if mut else ""
        h = f"""fn leaf(t: slice) -> result needs {{ native }} {{
    let u = subslice(t, 2, 2);
    {at}slice_put(u, 0, 35)
}}
fn relay(s: slice) -> result needs {{ native }} {{
    let t = subslice(s, 1, 6);
    {at}leaf(t)
}}"""
        yield Case(
            f"alias.subslice-nested-{'hit' if mut else 'disjoint'}", "alias",
            _loan_program(f"let n = value({at}relay(packed_slice({base}, 8)));\nif n != 35 {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, b=base: assert_eq(m.slice_put(b + 3, 2, 0, 35), Ok(35))),
            expected_mutation=mut,
        )

    # Branch-selected scalar address alias forwarded across helpers.
    for label, flag, p, q, mut in (
        ("true", True, 14, 24, True),
        ("false", False, 24, 17, True),
        ("disjoint", True, 20, 24, False),
    ):
        at = "@" if mut else ""
        h = f"""fn leaf(flag: bool, p: u64, q: u64) -> u64 needs {{ native }} {{
    let a = if flag {{ p }} else {{ q }};
    {at}packed_set(a, 35)
}}
fn relay(flag: bool, p: u64, q: u64) -> u64 needs {{ native }} {{ {at}leaf(flag, p, q) }}"""
        dst = p if flag else q
        yield Case(
            f"alias.branch-addr-{label}", "alias",
            _loan_program(f"let n = {at}relay({'true' if flag else 'false'}, {p}, {q});\nif n != 35 {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, d=dst: m.packed_set(d, 35)),
            expected_mutation=mut,
        )

    # Branch-selected slice alias forwarded across helpers.
    for label, s1, s2, mut in (("hit", 13, 24, True), ("disjoint", 20, 24, False)):
        at = "@" if mut else ""
        h = f"""fn leaf(flag: bool, a: slice, b: slice) -> result needs {{ native }} {{
    let target = if flag {{ a }} else {{ b }};
    {at}slice_put(target, 1, 35)
}}
fn relay(flag: bool, a: slice, b: slice) -> result needs {{ native }} {{ {at}leaf(flag, a, b) }}"""
        yield Case(
            f"alias.branch-slice-{label}", "alias",
            _loan_program(f"let n = value({at}relay(true, packed_slice({s1}, 4), packed_slice({s2}, 4)));\nif n != 35 {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, st=s1: assert_eq(m.slice_put(st, 4, 1, 35), Ok(35))),
            expected_mutation=mut,
        )

    # Record-carried scalar address forwarded through two helpers.
    for pos, mut in ((14, True), (20, False)):
        at = "@" if mut else ""
        h = f"""fn leaf(r: Addr) -> u64 needs {{ native }} {{ {at}packed_set(r.pos, 35) }}
fn relay(r: Addr) -> u64 needs {{ native }} {{ {at}leaf(r) }}"""
        yield Case(
            f"alias.record-addr-{'hit' if mut else 'disjoint'}", "alias",
            _loan_program(f"let n = {at}relay(Addr(pos: {pos}));\nif n != 35 {{ process_exit(4) }};",
                          decls="record Addr(pos: u64);", helpers=h),
            _sim_loan(lambda m, p=pos: m.packed_set(p, 35)),
            expected_mutation=mut,
        )

    # Generic record carrying a slice forwarded through two helpers.
    for start, mut in ((14, True), (20, False)):
        at = "@" if mut else ""
        h = f"""fn leaf(b: Buf<slice>) -> result needs {{ native }} {{ {at}slice_put(b.s, 0, 35) }}
fn relay(b: Buf<slice>) -> result needs {{ native }} {{ {at}leaf(b) }}"""
        yield Case(
            f"alias.record-slice-{'hit' if mut else 'disjoint'}", "alias",
            _loan_program(f"let n = value({at}relay(Buf(s: packed_slice({start}, 4))));\nif n != 35 {{ process_exit(4) }};",
                          decls="record Buf<T>(s: T);", helpers=h),
            _sim_loan(lambda m, st=start: assert_eq(m.slice_put(st, 4, 0, 35), Ok(35))),
            expected_mutation=mut,
        )

    # Enum-carried destination forwarded into helper match.
    for variant, pos, mut in (("At", 14, True), ("Far", 20, False)):
        at = "@" if mut else ""
        h = f"""fn leaf(d: Dest) -> u64 needs {{ native }} {{
    match d {{
        Dest.At(p) {{ {at}packed_set(p, 35) }}
        Dest.Far(p) {{ packed_set(p, 36) }}
    }}
}}"""
        val = 35 if variant == "At" else 36
        yield Case(
            f"alias.enum-addr-{'hit' if mut else 'disjoint'}", "alias",
            _loan_program(f"let n = {at}leaf(Dest.{variant}({pos}));\nif n != {val} {{ process_exit(4) }};",
                          decls="enum Dest { At(u64), Far(u64) }", helpers=h),
            _sim_loan(lambda m, p=pos, v=val: m.packed_set(p, v)),
            expected_mutation=mut,
        )

    # Fold-accumulated destination address alias inside helper.
    for base, mut in ((12, True), (18, False)):
        at = "@" if mut else ""
        h = f"""fn leaf(base: u64) -> u64 needs {{ native }} {{
    let p = fold i in range(2) with a = base {{ wrap_add(a, 1) }};
    {at}packed_set(p, 35)
}}"""
        yield Case(
            f"alias.fold-addr-{'hit' if mut else 'disjoint'}", "alias",
            _loan_program(f"let n = {at}leaf({base});\nif n != 35 {{ process_exit(4) }};", helpers=h),
            _sim_loan(lambda m, p=base + 2: m.packed_set(p, 35)),
            expected_mutation=mut,
        )

    # Subslice alias returned from helper, then passed to writer helper.
    for base, mut in ((13, True), (17, False)):
        at = "@" if mut else ""
        h = f"""fn narrow(s: slice) -> slice needs {{ native }} {{ subslice(s, 1, 2) }}
fn write_it(s: slice) -> result needs {{ native }} {{ {at}slice_put(s, 0, 35) }}"""
        yield Case(
            f"alias.return-subslice-{'hit' if mut else 'disjoint'}", "alias",
            _loan_program(f"let dst = narrow(packed_slice({base}, 4));\nlet n = value({at}write_it(dst));\nif n != 35 {{ process_exit(4) }};",
                          helpers=h),
            _sim_loan(lambda m, b=base: assert_eq(m.slice_put(b + 1, 2, 0, 35), Ok(35))),
            expected_mutation=mut,
        )

    # Deferred handler with forwarded subslice alias built from deferred context.
    h_def = """fn leaf(base: u64, x: u64) -> result needs { native } {
    let a = subslice(packed_slice(base, 4), 1, 2);
    @slice_put(a, 0, x)
}"""
    yield Case(
        "alias.defer-subslice-hit", "alias",
        _loan_program("let n = value(@run(plan, 35));\nif n != 35 { process_exit(4) };",
                      helpers=h_def, setup="let plan = defer(leaf, 13);"),
        _sim_loan(lambda m: assert_eq(m.slice_put(14, 2, 0, 35), Ok(35))),
        expected_mutation=True,
    )

    # Valid control: subslice alias runs after borrow scope ends.
    h_end = """fn leaf(s: slice) -> result needs { native } {
    let a = subslice(s, 1, 2);
    slice_put(a, 0, 35)
}
fn relay(s: slice) -> result needs { native } { leaf(s) }"""
    yield Case(
        "alias.ended-loan", "alias",
        _wrap_program(
            """if true {
    borrow view = packed_slice(14, 4);
    sample(view);
};
let n = value(relay(packed_slice(13, 4)));
if n != 35 { process_exit(4) };""",
            helpers=h_end,
        ),
        lambda m: (
            (rec := m.begin_loan(14, 4)),
            m.sample_loan(rec),
            m.end_loan(rec),
            assert_eq(m.slice_put(14, 2, 0, 35), Ok(35)),
            m.packed_write(0, WINDOW),
        ),
        expected_mutation=False,
    )


# =====================================================================
# Family 4: Region ownership, reset, transfer, reuse, and dynamic split
# =====================================================================

def _reset_cases():
    # Helper resets an active region while raw packed_slice loan overlaps [14, 18).
    h_wipe = "fn wipe(k: u64) -> result needs { native } { @region_reset(k) }"
    setup_r12 = (
        "let owner = value(region_open(12, 8));\n"
        "let w0 = value(region_put(owner, 2, 79));\n"
        "let w1 = value(region_put(owner, 3, 80));\n"
        "let w2 = value(region_put(owner, 4, 81));\n"
        "let w3 = value(region_put(owner, 5, 82));"
    )
    def sim_open12(m):
        k = m.region_open(12, 8).value
        for off, b in ((2, 79), (3, 80), (4, 81), (5, 82)):
            assert m.region_put(k, off, b) == Ok(b)
        m._tmp_owner = k

    yield Case(
        "reset.loan-reset-helper", "reset",
        _loan_program("let fresh = value(@wipe(owner));\nif value(region_get(fresh, 2)) != 0 { process_exit(4) };",
                      helpers=h_wipe, setup=setup_r12),
        _sim_loan(lambda m: assert_eq(m.region_get(m.region_reset(m._tmp_owner).value, 2), Ok(0)),
                  setup_fn=sim_open12),
        expected_mutation=True, use_regions=True,
    )

    # Helper resets and refills region with new 32-bit LE payload under live loan.
    h_refill = """fn reset_fill(k: u64) -> result needs { native } {
    let fresh = try @region_reset(k);
    let w = try @region_put32_le(fresh, 2, 555819297);
    ok(fresh)
}"""
    def sim_refill(m):
        fresh = m.region_reset(m._tmp_owner).value
        assert m.region_put32_le(fresh, 2, 555819297) == Ok(555819297)
    yield Case(
        "reset.loan-reset-refill", "reset",
        _loan_program("let fresh = value(@reset_fill(owner));\nif value(region_get(fresh, 2)) != 33 { process_exit(4) };",
                      helpers=h_refill, setup=setup_r12),
        _sim_loan(sim_refill, setup_fn=sim_open12),
        expected_mutation=True, use_regions=True,
    )

    # Helper finishes region and reopens same span [12, 20) + writes under live loan.
    h_reopen = """fn reuse_span(k: u64) -> result needs { native } {
    let done = try region_finish(k, ok(0));
    let fresh = try @region_open(12, 8);
    let w = try @region_put(fresh, 2, 35);
    ok(fresh)
}"""
    def sim_reopen(m):
        assert m.region_finish(m._tmp_owner, Ok(0)) == Ok(0)
        fresh = m.region_open(12, 8).value
        assert m.region_put(fresh, 2, 35) == Ok(35)
    yield Case(
        "reset.loan-reopen-reuse", "reset",
        _loan_program("let fresh = value(@reuse_span(owner));\nif value(region_get(fresh, 2)) != 35 { process_exit(4) };",
                      helpers=h_reopen, setup=setup_r12),
        _sim_loan(sim_reopen, setup_fn=sim_open12),
        expected_mutation=True, use_regions=True,
    )

    # Helper calls region_put through owner key overlapping live loan.
    h_rput = "fn poke_reg(k: u64, at: u64, b: u64) -> result needs { native } { @region_put(k, at, b) }"
    yield Case(
        "reset.loan-region-put", "reset",
        _loan_program("let n = value(@poke_reg(owner, 2, 35));\nif n != 35 { process_exit(4) };",
                      helpers=h_rput, setup=setup_r12),
        _sim_loan(lambda m: assert_eq(m.region_put(m._tmp_owner, 2, 35), Ok(35)), setup_fn=sim_open12),
        expected_mutation=True, use_regions=True,
    )

    # Helper calls region_copy from disjoint source region into overlapping dest region.
    h_rcopy = "fn copy_reg(dst: u64, src: u64) -> result needs { native } { @region_copy(dst, 2, src, 0, 4) }"
    setup_two = (
        setup_r12 + "\n"
        "let src = value(region_open(32, 8));\n"
        "let s0 = value(region_put32_le(src, 0, 589505315));"
    )
    def sim_open_two(m):
        sim_open12(m)
        s = m.region_open(32, 8).value
        assert m.region_put32_le(s, 0, 589505315) == Ok(589505315)
        m._tmp_src = s
    yield Case(
        "reset.loan-region-copy", "reset",
        _loan_program("let n = value(@copy_reg(owner, src));\nif n != 4 { process_exit(4) };",
                      helpers=h_rcopy, setup=setup_two),
        _sim_loan(lambda m: assert_eq(m.region_copy(m._tmp_owner, 2, m._tmp_src, 0, 4), Ok(4)),
                  setup_fn=sim_open_two),
        expected_mutation=True, use_regions=True,
    )

    # Partial overlap: region [16, 24) reset while loan covers [14, 18) -> bytes 16..17 zeroed.
    setup_r16 = (
        "let owner = value(region_open(16, 8));\n"
        "let w0 = value(region_put(owner, 0, 81));\n"
        "let w1 = value(region_put(owner, 1, 82));"
    )
    def sim_open16(m):
        k = m.region_open(16, 8).value
        assert m.region_put(k, 0, 81) == Ok(81)
        assert m.region_put(k, 1, 82) == Ok(82)
        m._tmp_owner = k
    yield Case(
        "reset.loan-partial-overlap", "reset",
        _loan_program("let fresh = value(@wipe(owner));\nif value(region_get(fresh, 0)) != 0 { process_exit(4) };",
                      helpers=h_wipe, setup=setup_r16),
        _sim_loan(lambda m: assert_eq(m.region_get(m.region_reset(m._tmp_owner).value, 0), Ok(0)),
                  setup_fn=sim_open16),
        expected_mutation=True, use_regions=True,
    )

    # Valid control: reset a DISJOINT region [24, 32) while loan [14, 18) is live.
    setup_r24 = (
        "let owner = value(region_open(24, 8));\n"
        "let w0 = value(region_put(owner, 0, 90));"
    )
    def sim_open24(m):
        k = m.region_open(24, 8).value
        assert m.region_put(k, 0, 90) == Ok(90)
        m._tmp_owner = k
    yield Case(
        "reset.ctrl-disjoint-reset", "reset",
        _loan_program("let fresh = value(wipe(owner));\nif value(region_get(fresh, 0)) != 0 { process_exit(4) };",
                      helpers=h_wipe.replace("@", ""), setup=setup_r24),
        _sim_loan(lambda m: assert_eq(m.region_get(m.region_reset(m._tmp_owner).value, 0), Ok(0)),
                  setup_fn=sim_open24),
        expected_mutation=False, use_regions=True,
    )

    # Valid control: region_transfer bumps directory generation without touching [12, 20).
    h_xfer = "fn xfer(k: u64) -> result needs { native } { region_transfer(k) }"
    yield Case(
        "reset.ctrl-transfer-live", "reset",
        _loan_program("let fresh = value(xfer(owner));\nif value(region_get(fresh, 2)) != 79 { process_exit(4) };",
                      helpers=h_xfer, setup=setup_r12),
        _sim_loan(lambda m: assert_eq(m.region_get(m.region_transfer(m._tmp_owner).value, 2), Ok(79)),
                  setup_fn=sim_open12),
        expected_mutation=False, use_regions=True,
    )

    # Valid control: scoped borrow ends BEFORE helper calls region_reset + refill, then new borrow reads.
    def sim_scoped_reuse(m):
        sim_open12(m)
        r1 = m.begin_loan(14, 4)
        m.sample_loan(r1)
        m.end_loan(r1)
        fresh = m.region_reset(m._tmp_owner).value
        assert m.region_put32_le(fresh, 2, 555819297) == Ok(555819297)
        r2 = m.begin_loan(14, 4)
        m.sample_loan(r2)
        m.end_loan(r2)
        m.packed_write(0, WINDOW)
    yield Case(
        "reset.ctrl-scoped-reuse", "reset",
        _wrap_program(
            setup_r12 + """
if true {
    borrow view1 = packed_slice(14, 4);
    sample(view1);
};
let fresh = value(reset_fill(owner));
if value(region_get(fresh, 2)) != 33 { process_exit(4) };
borrow view2 = packed_slice(14, 4);
sample(view2);""",
            helpers=h_refill.replace("@", ""),
        ),
        sim_scoped_reuse,
        expected_mutation=False, use_regions=True,
    )

    # Valid lifecycle controls: stale key after reset, stale key after transfer,
    # borrow lock + release, finish + reopen slot reuse, dynamic split ok/overlap.
    def sim_stale_reset(m):
        k1 = m.region_open(12, 8).value
        assert m.region_put(k1, 2, 79) == Ok(79)
        k2 = m.region_reset(k1).value
        m.emit_byte(m.region_get(k1, 2).code)
        m.emit_byte(m.region_put(k1, 2, 99).code)
        m.emit_byte(m.region_get(k2, 2).value)
        assert m.region_put(k2, 2, 35) == Ok(35)
        m.emit_byte(m.region_get(k2, 2).value)
        m.packed_write(0, WINDOW)
    yield Case(
        "reset.lifecycle-stale-reset", "reset",
        _wrap_program(
            """let k1 = value(region_open(12, 8));
let w1 = value(region_put(k1, 2, 79));
let k2 = value(wipe(k1));
let s1 = emit_byte(err_code(region_get(k1, 2)));
let s2 = emit_byte(err_code(region_put(k1, 2, 99)));
let s3 = emit_byte(value(region_get(k2, 2)));
let w2 = value(region_put(k2, 2, 35));
let s4 = emit_byte(value(region_get(k2, 2)));""",
            helpers=h_wipe.replace("@", ""),
        ),
        sim_stale_reset,
        expected_mutation=False, use_regions=True,
    )

    def sim_stale_transfer(m):
        k1 = m.region_open(12, 8).value
        assert m.region_put(k1, 2, 79) == Ok(79)
        k2 = m.region_transfer(k1).value
        m.emit_byte(m.region_get(k1, 2).code)
        m.emit_byte(m.region_get(k2, 2).value)
        m.packed_write(0, WINDOW)
    yield Case(
        "reset.lifecycle-stale-transfer", "reset",
        _wrap_program(
            """let k1 = value(region_open(12, 8));
let w1 = value(region_put(k1, 2, 79));
let k2 = value(xfer(k1));
let s1 = emit_byte(err_code(region_get(k1, 2)));
let s2 = emit_byte(value(region_get(k2, 2)));""",
            helpers=h_xfer,
        ),
        sim_stale_transfer,
        expected_mutation=False, use_regions=True,
    )

    def sim_borrow_lock(m):
        k1 = m.region_open(12, 8).value
        assert m.region_put(k1, 2, 79) == Ok(79)
        loan_k = m.region_borrow(k1, 2, 4).value
        m.emit_byte(m.region_reset(k1).code)
        m.emit_byte(m.region_put(k1, 0, 1).code)
        assert m.region_put(loan_k, 0, 35) == Ok(35)
        assert m.region_finish(loan_k, Ok(9)) == Ok(9)
        m.emit_byte(m.region_get(loan_k, 0).code)
        k2 = m.region_reset(k1).value
        m.emit_byte(m.region_get(k2, 2).value)
        m.packed_write(0, WINDOW)
    yield Case(
        "reset.lifecycle-borrow-lock", "reset",
        _wrap_program(
            """let k1 = value(region_open(12, 8));
let w1 = value(region_put(k1, 2, 79));
let lk = value(region_borrow(k1, 2, 4));
let e1 = emit_byte(err_code(region_reset(k1)));
let e2 = emit_byte(err_code(region_put(k1, 0, 1)));
let w2 = value(region_put(lk, 0, 35));
let fin = value(region_finish(lk, ok(9)));
if fin != 9 { process_exit(4) };
let e3 = emit_byte(err_code(region_get(lk, 0)));
let k2 = value(region_reset(k1));
let v2 = emit_byte(value(region_get(k2, 2)));""",
        ),
        sim_borrow_lock,
        expected_mutation=False, use_regions=True,
    )

    def sim_reopen_slot(m):
        k1 = m.region_open(12, 8).value
        assert m.region_put(k1, 2, 79) == Ok(79)
        assert m.region_finish(k1, Ok(0)) == Ok(0)
        k2 = m.region_open(12, 8).value
        assert (k2 & 63) == (k1 & 63) and k2 > k1
        m.emit_byte(m.region_get(k1, 2).code)
        m.emit_byte(m.region_get(k2, 2).value)
        assert m.region_put(k2, 2, 36) == Ok(36)
        m.emit_byte(m.region_get(k2, 2).value)
        m.packed_write(0, WINDOW)
    yield Case(
        "reset.lifecycle-reopen-slot", "reset",
        _wrap_program(
            """let k1 = value(region_open(12, 8));
let w1 = value(region_put(k1, 2, 79));
let fin = value(region_finish(k1, ok(0)));
let k2 = value(region_open(12, 8));
if (k2 & 63) != (k1 & 63) || k2 <= k1 { process_exit(4) };
let e1 = emit_byte(err_code(region_get(k1, 2)));
let v0 = emit_byte(value(region_get(k2, 2)));
let w2 = value(region_put(k2, 2, 36));
let v1 = emit_byte(value(region_get(k2, 2)));""",
        ),
        sim_reopen_slot,
        expected_mutation=False, use_regions=True,
    )

    # Dynamic split of [12, 20) driven by stdin into two disjoint reusable regions.
    def sim_split_ok(m):
        assert m.packed_read(60, 1) == Ok(1)
        mid = 1 + (m.packed_get(60) & 3)
        left = m.region_open(12, mid).value
        right = m.region_open(12 + mid, 8 - mid).value
        assert m.region_put(left, 0, 33) == Ok(33)
        assert m.region_put(right, 0, 35) == Ok(35)
        left2 = m.region_reset(left).value
        m.emit_byte(m.region_get(left2, 0).value)
        m.emit_byte(m.region_get(right, 0).value)
        assert m.region_finish(left2, Ok(0)) == Ok(0)
        assert m.region_finish(right, Ok(0)) == Ok(0)
        whole = m.region_open(12, 8).value
        m.emit_byte(m.region_len(whole).value)
        m.packed_write(0, WINDOW)
    yield Case(
        "reset.split-dynamic-ok", "reset",
        _wrap_program(
            """let got = value(packed_read(60, 1));
if got != 1 { process_exit(6) };
let mid = wrap_add(1, packed_get(60) & 3);
let left = value(region_open(12, mid));
let right = value(region_open(wrap_add(12, mid), sat_sub(8, mid)));
let w1 = value(region_put(left, 0, 33));
let w2 = value(region_put(right, 0, 35));
let left2 = value(region_reset(left));
let s1 = emit_byte(value(region_get(left2, 0)));
let s2 = emit_byte(value(region_get(right, 0)));
let f1 = value(region_finish(left2, ok(0)));
let f2 = value(region_finish(right, ok(0)));
let whole = value(region_open(12, 8));
let s3 = emit_byte(value(region_len(whole)));""",
            stdin=True,
        ),
        sim_split_ok,
        expected_mutation=False, stdin=b"\x03", use_regions=True,
    )

    # Overlapping split attempt returns err(16) cleanly without corrupting left region.
    def sim_split_overlap(m):
        left = m.region_open(12, 4).value
        assert m.region_put(left, 3, 42) == Ok(42)
        m.emit_byte(m.region_open(15, 4).code)
        m.emit_byte(m.region_get(left, 3).value)
        right = m.region_open(16, 4).value
        assert m.region_put(right, 0, 43) == Ok(43)
        m.emit_byte(m.region_get(right, 0).value)
        m.packed_write(0, WINDOW)
    yield Case(
        "reset.split-overlap-err", "reset",
        _wrap_program(
            """let left = value(region_open(12, 4));
let w1 = value(region_put(left, 3, 42));
let e1 = emit_byte(err_code(region_open(15, 4)));
let v1 = emit_byte(value(region_get(left, 3)));
let right = value(region_open(16, 4));
let w2 = value(region_put(right, 0, 43));
let v2 = emit_byte(value(region_get(right, 0)));""",
        ),
        sim_split_overlap,
        expected_mutation=False, use_regions=True,
    )


# =====================================================================
# Family 5: Seeded deterministic differential trace generator
# =====================================================================

def _generated_cases():
    rng = random.Random(SEED)

    # 1. Six multi-write helper traces (3..5 writes; 3 hitting at write >= 3, 3 disjoint).
    for idx in range(6):
        want_hit = idx < 3
        loan_start = rng.choice((10, 14, 18, 22))
        loan = range(loan_start, loan_start + 4)
        count = rng.choice((3, 4, 5))
        safe_addrs = [a for a in range(0, 56) if a not in loan]
        addrs = rng.sample(safe_addrs, count)
        if want_hit:
            addrs[-1] = rng.choice(list(loan))
        vals = [rng.randint(33, 58) for _ in range(count)]
        at = "@" if want_hit else ""
        lines = []
        for i, (a, v) in enumerate(zip(addrs, vals)):
            mark = at if (want_hit and i == count - 1) else ""
            if i < count - 1:
                lines.append(f"    let w{i} = {mark}packed_set({a}, {v});")
            else:
                lines.append(f"    {mark}packed_set({a}, {v})")
        helper = "fn write_seq() -> u64 needs { native } {\n" + "\n".join(lines) + "\n}"
        def sim_seq(m, pairs=tuple(zip(addrs, vals))):
            for a, v in pairs:
                m.packed_set(a, v)
        yield Case(
            f"gen.multi-{idx}-{'hit' if want_hit else 'disjoint'}", "generated",
            _loan_program(f"let n = {at}write_seq();\nif n != {vals[-1]} {{ process_exit(4) }};",
                          helpers=helper, loan=loan),
            _sim_loan(sim_seq, loan=loan),
            expected_mutation=want_hit,
        )

    # 2. Five data-dependent packed_copy traces driven by stdin (3 hit, 2 provably disjoint).
    for idx in range(5):
        want_hit = idx < 3
        loan_start = rng.choice((12, 16, 20))
        loan = range(loan_start, loan_start + 4)
        if want_hit:
            dst = loan_start - rng.choice((1, 2))
            n_val = (loan_start - dst) + rng.choice((1, 2))
            mask = 7
        else:
            dst = loan.stop + rng.choice((2, 4, 6))
            n_val = rng.choice((1, 2, 3))
            mask = 3
        src = 40 + idx
        at = "@" if want_hit else ""
        setup = f"let got = value(packed_read(60, 1));\nif got != 1 {{ process_exit(6) }};\nlet n = packed_get(60) & {mask};"
        helper = f"fn dyn_cp(d: u64, s: u64, n: u64) -> u64 needs {{ native }} {{ {at}packed_copy(d, s, n) }}"
        def sim_setup(m):
            assert m.packed_read(60, 1) == Ok(1)
        def sim_act(m, d=dst, s=src, msk=mask):
            m.packed_copy(d, s, m.packed_get(60) & msk)
        yield Case(
            f"gen.dyn-{idx}-{'hit' if want_hit else 'disjoint'}", "generated",
            _loan_program(f"let n2 = {at}dyn_cp({dst}, {src}, n);\nif n2 != n {{ process_exit(4) }};",
                          helpers=helper, setup=setup, loan=loan, stdin=True),
            _sim_loan(sim_act, setup_fn=sim_setup, loan=loan),
            expected_mutation=want_hit, stdin=bytes([n_val]),
        )

    # 3. Four forwarded alias traces (subslice + branch, 2 hit, 2 disjoint).
    for idx in range(4):
        want_hit = idx < 2
        loan_start = rng.choice((14, 20))
        loan = range(loan_start, loan_start + 4)
        off = rng.choice((1, 2))
        if want_hit:
            target = rng.choice(list(loan))
            s_hit = target - off
            s_alt = loan.stop + 4
        else:
            s_hit = loan.stop + 2
            s_alt = loan.stop + 8
        flag = (idx % 2 == 0)
        a_start, b_start = (s_hit, s_alt) if flag else (s_alt, s_hit)
        val = 33 + idx
        at = "@" if want_hit else ""
        helper = f"""fn leaf(flag: bool, a: slice, b: slice) -> result needs {{ native }} {{
    let chosen = if flag {{ a }} else {{ b }};
    let sub = subslice(chosen, {off}, 2);
    {at}slice_put(sub, 0, {val})
}}
fn relay(flag: bool, a: slice, b: slice) -> result needs {{ native }} {{ {at}leaf(flag, a, b) }}"""
        yield Case(
            f"gen.alias-{idx}-{'hit' if want_hit else 'disjoint'}", "generated",
            _loan_program(
                f"let n = value({at}relay({'true' if flag else 'false'}, packed_slice({a_start}, 6), packed_slice({b_start}, 6)));\n"
                f"if n != {val} {{ process_exit(4) }};",
                helpers=helper, loan=loan,
            ),
            _sim_loan(lambda m, st=s_hit + off, v=val: assert_eq(m.slice_put(st, 2, 0, v), Ok(v)), loan=loan),
            expected_mutation=want_hit,
        )

    # 4. Five region reset/reuse traces (3 overlapping live loan, 2 disjoint controls).
    for idx in range(5):
        want_hit = idx < 3
        loan_start = rng.choice((12, 18, 24))
        loan = range(loan_start, loan_start + 4)
        if want_hit:
            r_base = loan_start - rng.choice((0, 2))
            r_size = 6
        else:
            r_base = loan.stop + rng.choice((2, 4))
            r_size = 6
        fill_val = 40 + idx
        at = "@" if want_hit else ""
        helper = f"""fn cycle(k: u64) -> result needs {{ native }} {{
    let k2 = try {at}region_reset(k);
    let w = try {at}region_put(k2, 2, {fill_val});
    ok(k2)
}}"""
        setup = (
            f"let owner = value(region_open({r_base}, {r_size}));\n"
            f"let p0 = value(region_put(owner, 0, 77));\n"
            f"let p1 = value(region_put(owner, 1, 78));\n"
            f"let p2 = value(region_put(owner, 2, 79));\n"
            f"let p3 = value(region_put(owner, 3, 80));"
        )
        def sim_reg_setup(m, base=r_base, size=r_size):
            k = m.region_open(base, size).value
            for i, b in enumerate((77, 78, 79, 80)):
                assert m.region_put(k, i, b) == Ok(b)
            m._tmp_owner = k
        def sim_reg_act(m, fv=fill_val):
            k2 = m.region_reset(m._tmp_owner).value
            assert m.region_put(k2, 2, fv) == Ok(fv)
        yield Case(
            f"gen.reset-{idx}-{'hit' if want_hit else 'disjoint'}", "generated",
            _loan_program(f"let fresh = value({at}cycle(owner));\nif value(region_get(fresh, 2)) != {fill_val} {{ process_exit(4) }};",
                          helpers=helper, setup=setup, loan=loan),
            _sim_loan(sim_reg_act, setup_fn=sim_reg_setup, loan=loan),
            expected_mutation=want_hit, use_regions=True,
        )


def assert_eq(actual, expected):
    assert actual == expected, (actual, expected)
    return actual


def cases():
    yield from _three_cases()
    yield from _dynamic_cases()
    yield from _alias_cases()
    yield from _reset_cases()
    yield from _generated_cases()
