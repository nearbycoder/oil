"""Bounded workspace writes and the bytes a live Oil loan should observe."""
from dataclasses import dataclass
from itertools import product

END = 1 << 25
FRAME = 24
INITIAL = bytes(range(65, 65 + FRAME))
DATA = bytes(range(33, 33 + FRAME))
WORD = int.from_bytes(DATA[:8], "little")

HEADER = """fn value(r: result) -> u64 needs { native } {
    match r {
        ok(n) { n }
        err(e) { let ignored = fault("unexpected error", e); 0 }
    }
}

fn reset(base: u64, size: u64) -> unit needs { native } {
    for i in range(size) {
        let old = packed_set(wrap_add(base, i), wrap_add(65, i));
        let src = packed_set(wrap_add(64, i), wrap_add(33, i));
    }
}

fn mark_first(start: u64) -> unit needs { native } {
    for i in range(256) { let clear = packed_set(wrap_add(256, i), 0); };
    let mark = packed_set(wrap_add(256, packed_get(start)), 1);
}
"""
SAMPLE = "for i in range(slice_len(v)) { let sent = emit_byte(value(slice_get(v, i))); };"


@dataclass(frozen=True)
class Case:
    loan: range
    op: str
    dest: int  # literal first argument or the base of an independent slice
    count: int = 1  # span of a transfer or length of the writer's slice
    index: int = 0

    @property
    def name(self):
        fields = [self.op, self.loan.start, len(self.loan), self.dest]
        if self.op in ("packed_copy", "packed_read", "packed_remove", "slice_put"):
            fields.append(self.count)
        if self.op == "slice_put":
            fields.append(self.index)
        return "_".join(map(str, fields))

    @property
    def base(self):
        return 0 if self.loan.start <= FRAME else END - FRAME

    @property
    def destination(self):
        # Byte addresses, independent of the tool's interval comparisons.
        if self.op == "put_cell":
            return range(8 * self.dest, 8 * (self.dest + 1))
        if self.op == "packed_put_word":
            return range(self.dest, self.dest + 8)
        if self.op == "slice_put":
            assert 0 <= self.index < self.count
            return range(self.dest + self.index, self.dest + self.index + 1)
        return range(self.dest, self.dest + self.count)

    @property
    def overlap(self):
        return any(byte in self.loan for byte in self.destination)

    @property
    def readback(self):
        # Removing one byte leaves the last byte of the input unspecified.
        end = self.base + FRAME
        if self.op == "packed_remove" and self.count:
            tail = self.dest + self.count - 1
            assert tail not in self.loan
            return [range(self.base, tail), range(tail + 1, end)]
        return [range(self.base, end)]

    def trace(self):
        # Original bytes are unique. Removing the first shifts every kept
        # byte. Other stores use a separate alphabet, even for partial words.
        frame = bytearray(INITIAL)
        first = self.destination.start - self.base
        end = self.destination.stop - self.base
        assert 0 <= first <= end <= FRAME
        if self.op == "packed_remove":
            for i in range(first, end - 1):
                frame[i] = INITIAL[i + 1]
        else:
            frame[first:end] = DATA[:end - first]
        view = slice(self.loan.start - self.base, self.loan.stop - self.base)
        assert 0 <= view.start <= view.stop <= FRAME
        before, after = INITIAL[view], bytes(frame[view])
        assert (before != after) == self.overlap, self
        return before + after + b"".join(frame[r.start - self.base:r.stop - self.base] for r in self.readback)

    def action(self):
        p, n = self.dest, self.count
        if self.op == "slice_put":
            return f"value(slice_put(packed_slice({p}, {n}), {self.index}, 33))", 33
        if self.op == "packed_copy":
            return f"packed_copy({p}, 64, {n})", n
        if self.op == "packed_read":
            return f"value(packed_read({p}, {n}))", n
        if self.op == "packed_remove":
            return f"packed_remove({p}, {n}, 256)", max(0, n - 1)
        assert self.op in ("packed_set", "packed_put_word", "put_cell")
        value = 33 if self.op == "packed_set" else WORD
        return f"{self.op}({p}, {value})", value

    def function(self):
        action, expected = self.action()
        setup = f"\n    mark_first({self.dest});" if self.op == "packed_remove" and self.count else ""
        output = "\n    ".join(f"let out{i} = value(packed_write({r.start}, {len(r)}));"
                               for i, r in enumerate(self.readback) if r)
        return f"""
fn {self.name}() -> unit needs {{ native, stdin, stdout }} {{
    reset({self.base}, {FRAME});{setup}
    borrow v = packed_slice({self.loan.start}, {len(self.loan)});
    if !slice_valid(v) || slice_len(v) != {len(self.loan)} {{ process_exit(3) }};
    {SAMPLE}
    let n = {action};
    if n != {expected} {{ process_exit(4) }};
    {SAMPLE}
    {output}
}}
"""


def program(cases):
    functions = "".join(c.function() for c in cases)
    calls = "".join(f"    {c.name}();\n" for c in cases)
    return HEADER + functions + "\nfn main() -> unit needs { native, stdin, stdout } {\n" + calls + "}\n"


def spans(start, size):
    # Include the empty interval at every endpoint, even one past the end.
    for a in range(start, start + size + 1):
        for b in range(a, start + size + 1):
            yield range(a, b)


def cases():
    # All pairs of intervals in four bytes. For a slice writer, independently
    # choose a valid index, including bytes outside an overlapping descriptor.
    for start in (0, 6, END - 4):
        for loan, writer in product(spans(start, 4), repeat=2):
            p, n = writer.start, len(writer)
            yield Case(loan, "packed_copy", p, n)
            if not n or writer[-1] not in loan:
                yield Case(loan, "packed_remove", p, n)
            if n:
                yield Case(loan, "packed_read", p, n)
            if n == 1:
                yield Case(loan, "packed_set", p)
            for i in range(n):
                yield Case(loan, "slice_put", p, n, i)

    # Slide an eight-byte store by single bytes. Also address all aligned
    # stores as cells. Loan lengths straddle the store width on both sides.
    for base in (0, END - FRAME):
        for loan in spans(base, FRAME):
            if len(loan) in (0, 1, 7, 8, 9, FRAME):
                for p in range(base, base + FRAME - 7):
                    yield Case(loan, "packed_put_word", p)
                    if p % 8 == 0:
                        yield Case(loan, "put_cell", p // 8)
