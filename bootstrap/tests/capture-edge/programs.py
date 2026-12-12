"""Independent Oil programs and byte oracle for capture_end borrow edges."""
from dataclasses import dataclass
from textwrap import indent

END = 1 << 25        # 33,554,432 workspace bytes
CELLS = END >> 3     # 4,194,304 workspace cells

# Initialize windows with uppercase ASCII 'A'..'Z' (65..90). Every committed
# cell writes a non-uppercase byte in lane 0 and zeros in lanes 1..7, so any
# nonempty overlap changes at least one borrowed byte.
LOW_WINDOW = (0, 200)
HIGH_WINDOW = (END - 32, 32)

PRELUDE = """fn value(r: result) -> u64 needs { native } {
    match r {
        ok(n) { n }
        err(e) { let ignored = fault("unexpected error", e); 0 }
    }
}

fn expect_err(r: result, code: u64) -> unit needs { native } {
    match r {
        ok(n) { let ignored = fault("expected error", n); }
        err(e) { if e != code { let ignored = fault("wrong error", e); } }
    }
}

fn sample(borrow s: slice) -> unit needs { native, stdout } {
    for i in range(slice_len(s)) { let sent = emit_byte(value(slice_get(s, i))); }
}
"""


def initial_window(start, length):
    return bytes(65 + ((start + i) % 26) for i in range(length))


def commit_bytes(dest_cell, payload):
    """Map captured stdout bytes to exact little-endian cell bytes."""
    return dest_cell * 8, b"".join(bytes([b]) + bytes(7) for b in payload)


@dataclass(frozen=True)
class Case:
    name: str
    marked: str
    loan: range
    window: tuple
    commits: tuple = ()          # tuple of (dest_cell, payload_bytes)
    extra_stdout: bytes = b""    # stdout emitted outside capture (before final dump)
    expected_stderr: bytes = b""
    expected_exit: int = 0
    exited_early: bool = False   # True when program exits before after-sample/window dump
    timing: str = "during"       # "during" or "after"
    limit: bool = False          # True for documented real-limit probes (never hardcoded accepted)

    def trace(self):
        wstart, wlen = self.window
        orig = initial_window(wstart, wlen)
        frame = bytearray(orig)
        written_bytes = set()
        for dest_cell, payload in self.commits:
            start, raw = commit_bytes(dest_cell, payload)
            for off, byte in enumerate(raw):
                addr = start + off
                assert 0 <= addr < END, (self.name, addr)
                if wstart <= addr < wstart + wlen:
                    assert frame[addr - wstart] != byte, (self.name, addr, byte)
                    frame[addr - wstart] = byte
                written_bytes.add(addr)
        before = bytes(orig[a - wstart] for a in self.loan)
        if self.timing == "after" or self.exited_early:
            after = before
            overlaps = False
        else:
            after = bytes(frame[a - wstart] for a in self.loan)
            overlaps = any(a in written_bytes for a in self.loan)
            assert (before != after) == overlaps, (self.name, before, after, overlaps)
        return before, after, bytes(frame), overlaps

    def expected_stdout(self):
        before, after, frame, _ = self.trace()
        if self.exited_early:
            return before + self.extra_stdout
        return before + self.extra_stdout + after + frame


def make_program(window, loan_expr, action, *, helpers="", setup="",
                 pre_loan="", post_loan="", needs_stderr=False,
                 sample_inside=True):
    wstart, wlen = window
    effects = "native, stdout, stderr" if needs_stderr else "native, stdout"
    init_loop = (f"for i in range({wlen}) {{ "
                 f"let init = packed_set(wrap_add({wstart}, i), "
                 f"wrap_add(65, wrap_add({wstart}, i) % 26)); }};")
    lines = [init_loop]
    if setup:
        lines.append(setup)
    if pre_loan:
        lines.append(pre_loan)
    if sample_inside:
        lines.extend([
            f"borrow view = {loan_expr};",
            "sample(view);",
            action,
            "sample(view);",
        ])
    else:
        # Used when capture is already active before borrowing: read borrowed
        # bytes via slice_get (native only) so stdout capture is undisturbed,
        # commit, then emit the saved before-bytes and live after-bytes.
        lines.append(action)
    if post_loan:
        lines.append(post_loan)
    lines.append(f"if value(packed_write({wstart}, {wlen})) != {wlen} {{ process_exit(5) }};")
    body = indent("\n".join(lines), "    ")
    prefix = (helpers.strip() + "\n\n") if helpers.strip() else ""
    return f"{prefix}{PRELUDE}\nfn main() -> unit needs {{ {effects} }} {{\n{body}\n}}\n"


def std_case(name, loan_start, loan_len, dest, cap, emit_code, payload, *,
             window=LOW_WINDOW, helpers="", setup="", needs_stderr=False,
             overflow=False, invalid_begin=False, extra_stdout=b"",
             expected_stderr=b"", limit=False, mark_end=True):
    loan = range(loan_start, loan_start + loan_len)
    if invalid_begin:
        action = (f"expect_err(capture_begin({dest}, {cap}), 22);\n"
                  + (f"{emit_code}\n" if emit_code else "")
                  + "expect_err(capture_end(), 9);")
        commits = ()
    elif overflow:
        action = (f"let begin = value(capture_begin({dest}, {cap}));\n"
                  "if begin != 0 { process_exit(3) };\n"
                  + (f"{emit_code}\n" if emit_code else "")
                  + "expect_err(capture_end(), 27);")
        commits = ()
    else:
        end_call = "@capture_end()" if mark_end else "capture_end()"
        action = (f"let begin = value(capture_begin({dest}, {cap}));\n"
                  "if begin != 0 { process_exit(3) };\n"
                  + (f"{emit_code}\n" if emit_code else "")
                  + f"let committed = value({end_call});\n"
                  + f"if committed != {len(payload)} {{ process_exit(4) }};")
        commits = ((dest, payload),) if payload else ()
    marked = make_program(
        window, f"packed_slice({loan_start}, {loan_len})", action,
        helpers=helpers, setup=setup, needs_stderr=needs_stderr,
    )
    return Case(
        name=name, marked=marked, loan=loan, window=window, commits=commits,
        extra_stdout=extra_stdout, expected_stderr=expected_stderr, limit=limit,
    )


def edge_cases():
    # 1. Cell-straddling loan [14, 18) (same geometry as transfer.capture-1/2/3).
    for cell in (0, 1, 2, 3):
        yield std_case(f"edge.straddle-cell{cell}", 14, 4, cell, 1, 'write("!");', b"!",
                       mark_end=(cell in (1, 2)))

    # 2. Exact 1-byte FIRST overlap: loan [15, 19), byte 15 is last byte of cell 1.
    yield std_case("edge.first1-before", 15, 4, 0, 1, 'write("!");', b"!", mark_end=False)
    yield std_case("edge.first1-hit-single", 15, 4, 1, 1, 'write("!");', b"!")
    yield std_case("edge.first1-hit-multi", 15, 4, 0, 2, 'write("ab");', b"ab")
    yield std_case("edge.first1-after", 15, 4, 3, 1, 'write("!");', b"!", mark_end=False)

    # 3. Exact 1-byte LAST overlap: loan [13, 17), byte 16 is first byte of cell 2.
    yield std_case("edge.last1-before", 13, 4, 0, 1, 'write("!");', b"!", mark_end=False)
    yield std_case("edge.last1-hit-single", 13, 4, 2, 1, 'write("!");', b"!")
    yield std_case("edge.last1-after", 13, 4, 3, 1, 'write("!");', b"!", mark_end=False)

    # 4. Spanning loan [15, 25): 1 byte in cell 1, all of cell 2, 1 byte in cell 3.
    for cell, tag in ((0, "before"), (1, "first1"), (2, "mid"), (3, "last1"), (4, "after")):
        yield std_case(f"edge.span-{tag}", 15, 10, cell, 1, 'write("!");', b"!",
                       mark_end=(cell in (1, 2, 3)))

    # 5. Exact 0-byte-gap adjacent controls on cell-aligned loan [16, 24) and 1-byte edges.
    yield std_case("edge.aligned-adj-before", 16, 8, 1, 1, 'write("!");', b"!", mark_end=False)
    yield std_case("edge.aligned-adj-before-2", 16, 8, 0, 2, 'write("ab");', b"ab", mark_end=False)
    yield std_case("edge.aligned-hit-first", 16, 8, 0, 3, 'write("abc");', b"abc")
    yield std_case("edge.aligned-hit-exact", 16, 8, 2, 1, 'write("!");', b"!")
    yield std_case("edge.aligned-hit-last", 16, 8, 2, 2, 'write("ab");', b"ab")
    yield std_case("edge.aligned-adj-after", 16, 8, 3, 1, 'write("!");', b"!", mark_end=False)

    yield std_case("edge.byte16-adj-before", 16, 1, 1, 1, 'write("!");', b"!", mark_end=False)
    yield std_case("edge.byte16-hit", 16, 1, 2, 1, 'write("!");', b"!")
    yield std_case("edge.byte23-hit", 23, 1, 2, 1, 'write("!");', b"!")
    yield std_case("edge.byte23-adj-after", 23, 1, 3, 1, 'write("!");', b"!", mark_end=False)

    # 6. Empty loan inside a committed cell must stay untouched.
    yield std_case("edge.empty-loan", 16, 0, 2, 1, 'write("!");', b"!", mark_end=False)

    # 7. Workspace start (byte 0) and workspace end (byte 33,554,431 = cell 4,194,303).
    yield std_case("edge.ws-start-hit", 0, 1, 0, 1, 'write("!");', b"!")
    yield std_case("edge.ws-start-adj-after", 0, 1, 1, 1, 'write("!");', b"!", mark_end=False)

    last_cell = CELLS - 1
    yield std_case("edge.ws-end-adj-before", END - 1, 1, last_cell - 1, 1, 'write("!");', b"!",
                   window=HIGH_WINDOW, mark_end=False)
    yield std_case("edge.ws-end-cap-over-len1", END - 1, 1, last_cell - 1, 2, 'write("!");', b"!",
                   window=HIGH_WINDOW, mark_end=False)
    yield std_case("edge.ws-end-hit-2", END - 1, 1, last_cell - 1, 2, 'write("ab");', b"ab",
                   window=HIGH_WINDOW)
    yield std_case("edge.ws-end-hit-last", END - 1, 1, last_cell, 1, 'write("!");', b"!",
                   window=HIGH_WINDOW)
    yield std_case("edge.ws-end-overflow", END - 1, 1, last_cell - 1, 2, 'write("abc");', b"abc",
                   window=HIGH_WINDOW, overflow=True, mark_end=False)
    yield std_case("edge.ws-end-invalid-cap", END - 1, 1, last_cell - 1, 3, "", b"",
                   window=HIGH_WINDOW, invalid_begin=True, mark_end=False)
    yield std_case("edge.ws-end-zero-cap", END - 1, 1, CELLS, 0, "", b"",
                   window=HIGH_WINDOW, mark_end=False)


def length_cases():
    # Storage capacity [0, 32) (cells 0..4) strictly encloses loan [16, 24) (cell 2).
    # Commits of length 0..2 stop at or before byte 16; length 3..4 hit cell 2;
    # length >= 5 overflows capacity 4 and discards everything.
    yield std_case("length.zero-none", 16, 8, 0, 4, "", b"", mark_end=False)
    yield std_case("length.zero-empty-str", 16, 8, 0, 4, 'write("");', b"", mark_end=False)
    yield std_case("length.zero-packed", 16, 8, 0, 4, "let nw = value(packed_write(32, 0));\nif nw != 0 { process_exit(6) };", b"", mark_end=False)
    yield std_case("length.zero-cells", 16, 8, 0, 4, "let nw = write_cells(4, 0);", b"", mark_end=False)

    yield std_case("length.str-1", 16, 8, 0, 4, 'write("!");', b"!", mark_end=False)
    yield std_case("length.str-2-adj", 16, 8, 0, 4, 'write("ab");', b"ab", mark_end=False)
    yield std_case("length.str-3-hit", 16, 8, 0, 4, 'write("abc");', b"abc")
    yield std_case("length.str-4-full", 16, 8, 0, 4, 'write("abcd");', b"abcd")
    yield std_case("length.str-5-overflow", 16, 8, 0, 4, 'write("abcde");', b"abcde", overflow=True, mark_end=False)
    yield std_case("length.small-cap-overflow", 16, 8, 2, 1, 'write("ab");', b"ab", overflow=True, mark_end=False)

    # print newline, UTF-8 multi-byte literals, known-length bytes locals.
    yield std_case("length.print-2-adj", 16, 8, 0, 4, 'print("a");', b"a\n", mark_end=False)
    yield std_case("length.print-3-hit", 16, 8, 0, 4, 'print("ab");', b"ab\n")
    yield std_case("length.mix-write-print-hit", 16, 8, 0, 4, 'write("a");\nprint("b");', b"ab\n")
    yield std_case("length.utf8-2-adj", 16, 8, 0, 4, 'write("λ");', "λ".encode("utf-8"), mark_end=False)
    yield std_case("length.utf8-3-hit", 16, 8, 0, 4, 'print("λ");', "λ\n".encode("utf-8"))
    yield std_case("length.local-bytes-2-adj", 16, 8, 0, 4, 'let s = "ab";\nwrite(s);', b"ab", mark_end=False)
    yield std_case("length.local-bytes-3-hit", 16, 8, 0, 4, 'let s = "ab";\nprint(s);', b"ab\n")

    # emit_byte (exact 1 byte even when the byte value is dynamic).
    yield std_case("length.emit-2-adj", 16, 8, 0, 4,
                   "let e0 = emit_byte(33);\nlet e1 = emit_byte(wrap_add(packed_get(0), 32));",
                   b"!a", mark_end=False)
    yield std_case("length.emit-3-hit", 16, 8, 0, 4,
                   "let e0 = emit_byte(33);\nlet e1 = emit_byte(34);\nlet e2 = emit_byte(wrap_add(packed_get(0), 32));",
                   b'!"a')

    # Unsigned and signed decimal widths.
    yield std_case("length.u64-99-adj", 16, 8, 0, 4, "write(99);", b"99", mark_end=False)
    yield std_case("length.u64-100-hit", 16, 8, 0, 4, "write(100);", b"100")
    yield std_case("length.u64-print-99-hit", 16, 8, 0, 4, "print(99);", b"99\n")
    yield std_case("length.i64-neg9-adj", 16, 8, 0, 4, "write(-9);", b"-9", mark_end=False)
    yield std_case("length.i64-neg10-hit", 16, 8, 0, 4, "write(-10);", b"-10")
    yield std_case("length.i64-print-neg9-hit", 16, 8, 0, 4, "print(-9);", b"-9\n")

    # Maximum 64-bit decimal widths: 20 bytes for i64 MIN, 21 bytes for print(u64 MAX).
    yield std_case("length.i64-min-adj", 160, 8, 0, 24, "write(-9223372036854775808);",
                   b"-9223372036854775808", mark_end=False)
    yield std_case("length.i64-min-hit", 152, 8, 0, 24, "write(-9223372036854775808);",
                   b"-9223372036854775808")
    yield std_case("length.u64-max-print-adj", 168, 8, 0, 24, "print(18446744073709551615);",
                   b"18446744073709551615\n", mark_end=False)
    yield std_case("length.u64-max-print-hit", 160, 8, 0, 24, "print(18446744073709551615);",
                   b"18446744073709551615\n")

    # Place source bytes outside LOW_WINDOW (bytes 200..203 and cells 32..35)
    # so LOW_WINDOW's oracle remains unmodified by setup.
    src_setup = (
        "let s0 = packed_set(200, 97);\n"
        "let s1 = packed_set(201, 98);\n"
        "let s2 = packed_set(202, 99);\n"
        "let c0 = put_cell(32, 120);\n"
        "let c1 = put_cell(33, 121);\n"
        "let c2 = put_cell(34, 122);"
    )
    yield std_case("length.packed-write-2-adj", 16, 8, 0, 4,
                   "let nw = value(packed_write(200, 2));\nif nw != 2 { process_exit(6) };",
                   b"ab", setup=src_setup, mark_end=False)
    yield std_case("length.packed-write-3-hit", 16, 8, 0, 4,
                   "let nw = value(packed_write(200, 3));\nif nw != 3 { process_exit(6) };",
                   b"abc", setup=src_setup)
    yield std_case("length.packed-write-invalid-adj", 16, 8, 0, 4,
                   'write("ab");\nexpect_err(packed_write(33554432, 1), 22);',
                   b"ab", mark_end=False)
    yield std_case("length.packed-write-invalid-hit", 16, 8, 0, 4,
                   'write("abc");\nexpect_err(packed_write(33554432, 1), 22);',
                   b"abc")
    yield std_case("length.write-cells-2-adj", 16, 8, 0, 4,
                   "let nw = write_cells(32, 2);",
                   b"xy", setup=src_setup, mark_end=False)
    yield std_case("length.write-cells-3-hit", 16, 8, 0, 4,
                   "let nw = write_cells(32, 3);",
                   b"xyz", setup=src_setup)

    # stderr output during capture must not count toward stdout cells or drop tracking.
    yield std_case("length.stderr-ignored-adj", 16, 8, 0, 4,
                   'write("ab");\nlet ew = value(write_error("diag"));\nif ew != 4 { process_exit(6) };',
                   b"ab", needs_stderr=True, expected_stderr=b"diag", mark_end=False)
    yield std_case("length.stderr-ignored-hit", 16, 8, 0, 4,
                   'write("abc");\nlet ew = value(write_error("diag"));\nif ew != 4 { process_exit(6) };',
                   b"abc", needs_stderr=True, expected_stderr=b"diag")

    # Runtime-variable written lengths where storage or runtime stays disjoint (safe controls).
    yield std_case("length.var-safe-storage-bytes", 16, 8, 0, 2,
                   'write(if packed_get(0) == 65 { "ab" } else { "a" });',
                   b"ab", mark_end=False)
    yield std_case("length.var-safe-storage-packed", 16, 8, 0, 2,
                   "let nw = value(packed_write(200, if packed_get(0) == 65 { 2 } else { 1 }));\nif nw != 2 { process_exit(6) };",
                   b"ab", setup=src_setup, mark_end=False)
    yield std_case("length.var-cap-over-short-run", 16, 8, 0, 4,
                   'write(if packed_get(0) == 65 { "ab" } else { "abc" });',
                   b"ab", mark_end=False)


def state_cases():
    # 1. Capture begins and writes BEFORE borrow; capture_end commits DURING borrow.
    for dest, tag in ((2, "hit"), (3, "safe")):
        end_call = "@capture_end()" if dest == 2 else "capture_end()"
        action = f"""let begin = value(capture_begin({dest}, 1));
if begin != 0 {{ process_exit(3) }};
write("!");
borrow view = packed_slice(14, 4);
let b0 = value(slice_get(view, 0));
let b1 = value(slice_get(view, 1));
let b2 = value(slice_get(view, 2));
let b3 = value(slice_get(view, 3));
let committed = value({end_call});
if committed != 1 {{ process_exit(4) }};
let s0 = emit_byte(b0);
let s1 = emit_byte(b1);
let s2 = emit_byte(b2);
let s3 = emit_byte(b3);
sample(view);"""
        yield Case(
            name=f"state.begin-before-loan-{tag}",
            marked=make_program(LOW_WINDOW, "packed_slice(14, 4)", action, sample_inside=False),
            loan=range(14, 18), window=LOW_WINDOW, commits=((dest, b"!"),),
        )

    # 2. Capture begins and writes before a scoped loan; loan ENDS before capture_end commits.
    ended_action = """let begin = value(capture_begin(2, 1));
if begin != 0 { process_exit(3) };
write("!");
let b0 = if true {
    borrow view = packed_slice(14, 4);
    value(slice_get(view, 0))
} else { 0 };
let b1 = if true {
    borrow view = packed_slice(14, 4);
    value(slice_get(view, 1))
} else { 0 };
let b2 = if true {
    borrow view = packed_slice(14, 4);
    value(slice_get(view, 2))
} else { 0 };
let b3 = if true {
    borrow view = packed_slice(14, 4);
    value(slice_get(view, 3))
} else { 0 };
let committed = value(capture_end());
if committed != 1 { process_exit(4) };
let e0 = emit_byte(b0);
let e1 = emit_byte(b1);
let e2 = emit_byte(b2);
let e3 = emit_byte(b3);
let f0 = emit_byte(b0);
let f1 = emit_byte(b1);
let f2 = emit_byte(b2);
let f3 = emit_byte(b3);"""
    yield Case(
        name="state.end-after-loan-ended",
        marked=make_program(LOW_WINDOW, "packed_slice(14, 4)", ended_action, sample_inside=False),
        loan=range(14, 18), window=LOW_WINDOW, commits=((2, b"!"),), timing="after",
    )

    # 3. Nested capture_begin returns EBUSY (16) and must not replace outer capture.
    yield Case(
        name="state.nested-outer-hit",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let begin = value(capture_begin(2, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'expect_err(capture_begin(3, 1), 16);\n'
            'write("!");\n'
            'let committed = value(@capture_end());\n'
            'if committed != 1 { process_exit(4) };',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((2, b"!"),),
    )
    yield Case(
        name="state.nested-outer-safe",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let begin = value(capture_begin(3, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'expect_err(capture_begin(2, 1), 16);\n'
            'write("!");\n'
            'let committed = value(capture_end());\n'
            'if committed != 1 { process_exit(4) };',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((3, b"!"),),
    )
    yield Case(
        name="state.nested-after-overflow",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let begin = value(capture_begin(3, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'write("ab");\n'
            'expect_err(capture_begin(2, 1), 16);\n'
            'write("!");\n'
            'expect_err(capture_end(), 27);',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=(),
    )

    # 4. Invalid capture_begin (EINVAL = 22) leaves state idle.
    yield Case(
        name="state.invalid-then-hit",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'expect_err(capture_begin(4194304, 1), 22);\n'
            'let begin = value(capture_begin(2, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'write("!");\n'
            'let committed = value(@capture_end());\n'
            'if committed != 1 { process_exit(4) };',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((2, b"!"),),
    )
    yield Case(
        name="state.invalid-only",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'expect_err(capture_begin(4194304, 1), 22);\n'
            'write("!");\n'
            'expect_err(capture_end(), 9);',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=(), extra_stdout=b"!",
    )

    # 5. Sequential captures: unconditional capture_end resets state to idle (even after overflow).
    yield Case(
        name="state.seq-safe-then-hit",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let b1 = value(capture_begin(3, 1));\n'
            'if b1 != 0 { process_exit(3) };\n'
            'write("a");\n'
            'let c1 = value(capture_end());\n'
            'if c1 != 1 { process_exit(4) };\n'
            'let b2 = value(capture_begin(2, 1));\n'
            'if b2 != 0 { process_exit(6) };\n'
            'write("!");\n'
            'let c2 = value(@capture_end());\n'
            'if c2 != 1 { process_exit(7) };',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((3, b"a"), (2, b"!")),
    )
    yield Case(
        name="state.seq-overflow-then-hit",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let b1 = value(capture_begin(2, 1));\n'
            'if b1 != 0 { process_exit(3) };\n'
            'write("ab");\n'
            'expect_err(capture_end(), 27);\n'
            'let b2 = value(capture_begin(2, 1));\n'
            'if b2 != 0 { process_exit(6) };\n'
            'write("!");\n'
            'let c2 = value(@capture_end());\n'
            'if c2 != 1 { process_exit(7) };',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((2, b"!"),),
    )
    yield Case(
        name="state.cond-end-then-nested",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let b1 = value(capture_begin(3, 1));\n'
            'if b1 != 0 { process_exit(3) };\n'
            'write("a");\n'
            'if packed_get(0) == 0 { let _discard_end = capture_end(); };\n'
            'expect_err(capture_begin(2, 1), 16);\n'
            'write("!");\n'
            'expect_err(capture_end(), 27);',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=(),
    )

    # 6. Helper that calls capture_begin prevents a false positive on an inner begin.
    yield Case(
        name="state.helper-opened-disjoint",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let b1 = value(open_disjoint());\n'
            'if b1 != 0 { process_exit(3) };\n'
            'expect_err(capture_begin(2, 1), 16);\n'
            'write("!");\n'
            'let c1 = value(capture_end());\n'
            'if c1 != 1 { process_exit(4) };',
            helpers="fn open_disjoint() -> result needs { native, stdout } { capture_begin(3, 1) }",
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((3, b"!"),),
    )

    # 7. Two simultaneous live loans: [0, 8) (cell 0) and [24, 32) (cell 3).
    for tag, dest, cap, text, hit in (
        ("between", 1, 2, "ab", False),
        ("hit-first", 0, 1, "!", True),
        ("hit-second", 1, 3, "abc", True),
    ):
        end_call = "@capture_end()" if hit else "capture_end()"
        sample_loan = "a" if tag == "hit-first" else "b"
        loan = range(0, 8) if tag == "hit-first" else range(24, 32)
        action = f"""borrow a = packed_slice(0, 8);
borrow b = packed_slice(24, 8);
sample({sample_loan});
let begin = value(capture_begin({dest}, {cap}));
if begin != 0 {{ process_exit(3) }};
write("{text}");
let committed = value({end_call});
if committed != {len(text)} {{ process_exit(4) }};
sample({sample_loan});"""
        yield Case(
            name=f"state.two-loans-{tag}",
            marked=make_program(LOW_WINDOW, "packed_slice(0, 8)", action, sample_inside=False),
            loan=loan, window=LOW_WINDOW, commits=((dest, text.encode("ascii")),),
        )

    # 8. Subslice, generic record field, and eager call argument wrapping capture_end.
    for dest, tag in ((2, "hit"), (3, "safe")):
        end_call = "@capture_end()" if dest == 2 else "capture_end()"
        action = (f'let begin = value(capture_begin({dest}, 1));\n'
                  'if begin != 0 { process_exit(3) };\n'
                  f'write("!");\n'
                  f'let committed = value({end_call});\n'
                  'if committed != 1 { process_exit(4) };')
        yield Case(
            name=f"state.subslice-{tag}",
            marked=make_program(LOW_WINDOW, "subslice(packed_slice(12, 8), 2, 4)", action),
            loan=range(14, 18), window=LOW_WINDOW, commits=((dest, b"!"),),
        )
        yield Case(
            name=f"state.record-field-{tag}",
            marked=make_program(
                LOW_WINDOW, "box.part", action,
                helpers="record Box<T>(part: T);",
                setup="let box = Box(part: packed_slice(14, 4));",
            ),
            loan=range(14, 18), window=LOW_WINDOW, commits=((dest, b"!"),),
        )

    yield Case(
        name="state.eager-arg-hit",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let begin = value(capture_begin(2, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'write("!");\n'
            'let committed = keep(value(@capture_end()));\n'
            'if committed != 1 { process_exit(4) };',
            helpers="fn keep(x: u64) -> u64 { x }",
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((2, b"!"),),
    )

    # 9. Grouping, match subject, and unconditional exit before capture_end.
    yield Case(
        name="state.grouped-hit",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let begin = value(capture_begin(2, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'write("!");\n'
            'let committed = value((@capture_end()));\n'
            'if committed != 1 { process_exit(4) };',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((2, b"!"),),
    )
    yield Case(
        name="state.match-subject-hit",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let begin = value(capture_begin(2, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'write("!");\n'
            'let committed = match @capture_end() { ok(n) { n } err(e) { process_exit(4); 0 } };\n'
            'if committed != 1 { process_exit(6) };',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((2, b"!"),),
    )
    yield Case(
        name="state.exit-before-end",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let begin = value(capture_begin(2, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'write("!");\n'
            'process_exit(0);\n'
            'let committed = value(capture_end());\n'
            'if committed != 1 { process_exit(4) };',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=(),
        expected_exit=0, exited_early=True,
    )
    yield Case(
        name="state.bad-write-cells-exits",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let begin = value(capture_begin(2, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'let bad = write_cells(0, 4097);\n'
            'let committed = value(capture_end());\n'
            'if committed != 1 { process_exit(4) };',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=(),
        expected_exit=2, exited_early=True,
    )


def limit_cases():
    # Documented real-limit probes: every case mutates the borrowed slice in
    # ordinary execution. Strict checking may accept (limit) or reject at the
    # marked site (protected); acceptance is never hardcoded as required.
    src_setup = (
        "let s0 = packed_set(200, 97);\n"
        "let s1 = packed_set(201, 98);\n"
        "let s2 = packed_set(202, 99);"
    )
    yield std_case("limit.var-bytes", 16, 8, 0, 4,
                   'write(if packed_get(0) == 65 { "abc" } else { "ab" });',
                   b"abc", limit=True)
    yield std_case("limit.var-int", 16, 8, 0, 4,
                   "write(if packed_get(0) == 65 { 100 } else { 99 });",
                   b"100", limit=True)
    yield std_case("limit.var-packed-write", 16, 8, 0, 4,
                   "let nw = value(packed_write(200, if packed_get(0) == 65 { 3 } else { 2 }));\nif nw != 3 { process_exit(6) };",
                   b"abc", setup=src_setup, limit=True)
    yield Case(
        name="limit.var-dest",
        marked=make_program(
            LOW_WINDOW, "packed_slice(16, 8)",
            'let begin = value(capture_begin(if packed_get(0) == 65 { 2 } else { 3 }, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'write("!");\n'
            'let committed = value(@capture_end());\n'
            'if committed != 1 { process_exit(4) };',
        ),
        loan=range(16, 24), window=LOW_WINDOW, commits=((2, b"!"),), limit=True,
    )
    yield Case(
        name="limit.var-cap",
        marked=make_program(
            LOW_WINDOW, "packed_slice(16, 8)",
            'let begin = value(capture_begin(2, if packed_get(0) == 65 { 1 } else { 2 }));\n'
            'if begin != 0 { process_exit(3) };\n'
            'write("!");\n'
            'let committed = value(@capture_end());\n'
            'if committed != 1 { process_exit(4) };',
        ),
        loan=range(16, 24), window=LOW_WINDOW, commits=((2, b"!"),), limit=True,
    )
    yield Case(
        name="limit.if-cond-end",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            'let begin = value(capture_begin(2, 1));\n'
            'if begin != 0 { process_exit(3) };\n'
            'write("!");\n'
            'if value(@capture_end()) != 1 { process_exit(4) };',
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((2, b"!"),), limit=True,
    )
    yield std_case("limit.branch-write", 16, 8, 2, 1,
                   'if packed_get(0) == 65 { write("!") };',
                   b"!", limit=True)
    yield std_case("limit.loop-write", 16, 8, 0, 4,
                   "for i in range(3) { let b = emit_byte(33); };",
                   b"!!!", limit=True)
    yield std_case("limit.helper-write", 16, 8, 2, 1,
                   "say();", b"!",
                   helpers='fn say() -> unit needs { stdout } { write("!") }',
                   limit=True)
    yield Case(
        name="limit.helper-capture",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            "let committed = @commit_cell2();\nif committed != 1 { process_exit(4) };",
            helpers=(
                "fn commit_cell2() -> u64 needs { native, stdout } {\n"
                "    let begin = value(capture_begin(2, 1));\n"
                "    if begin != 0 { process_exit(3) };\n"
                '    write("!");\n'
                "    value(@capture_end())\n"
                "}"
            ),
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((2, b"!"),), limit=True,
    )
    yield Case(
        name="limit.borrow-param-capture",
        marked=make_program(
            LOW_WINDOW, "packed_slice(14, 4)",
            "@edit(packed_slice(14, 4));",
            helpers=(
                "fn edit(borrow v: slice) -> unit needs { native, stdout } {\n"
                "    sample(v);\n"
                "    let begin = value(capture_begin(2, 1));\n"
                "    if begin != 0 { process_exit(3) };\n"
                '    write("!");\n'
                "    let committed = value(@capture_end());\n"
                "    if committed != 1 { process_exit(4) };\n"
                "    sample(v)\n"
                "}"
            ),
            sample_inside=False,
        ),
        loan=range(14, 18), window=LOW_WINDOW, commits=((2, b"!"),), limit=True,
    )
    yield Case(
        name="limit.deferred-write",
        marked=make_program(
            LOW_WINDOW, "packed_slice(16, 8)",
            "let plan = defer(say_cb, 0);\n"
            "let begin = value(capture_begin(2, 1));\n"
            "if begin != 0 { process_exit(3) };\n"
            "let r = value(run(plan, 0));\n"
            "if r != 0 { process_exit(6) };\n"
            "let committed = value(@capture_end());\n"
            "if committed != 1 { process_exit(4) };",
            helpers='fn say_cb(a: u64, b: u64) -> result needs { stdout } { write("!"); ok(0) }',
        ),
        loan=range(16, 24), window=LOW_WINDOW, commits=((2, b"!"),), limit=True,
    )


def cases():
    yield from edge_cases()
    yield from length_cases()
    yield from state_cases()
    yield from limit_cases()
