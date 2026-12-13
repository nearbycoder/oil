"""Independent byte-level and region-directory operational model for Oil SAFE-1.

Models Oil packed workspace bytes, stdout capture commits, live slice loans,
and bootstrap/lib/regions/regions.oil ownership/generation/reset rules directly
in Python, independent of the Oil compiler and code generator.
"""
from dataclasses import dataclass

WINDOW = 64
MEM_SIZE = 512
REGION_CAPACITY = (4194304 - 1 - 64 * 6) * 8
MAX_GEN = (1 << 57) - 1
INITIAL_WINDOW = bytes(65 + (i % 26) for i in range(WINDOW))
WORD_BYTES = b"12345678"
WORD_U64 = int.from_bytes(WORD_BYTES, "little")


@dataclass(frozen=True)
class Ok:
    value: int


@dataclass(frozen=True)
class Err:
    code: int


@dataclass
class _RegionSlot:
    owner_key: int = 0
    owner_base: int = 0
    owner_size: int = 0
    loan_key: int = 0
    loan_base: int = 0
    loan_size: int = 0


@dataclass
class _LoanRecord:
    start: int
    length: int
    before: bytes
    written: set
    after: bytes = b""

    @property
    def span(self):
        return range(self.start, self.start + self.length)

    @property
    def overlaps(self):
        return any(addr in self.written for addr in self.span)

    @property
    def mutated(self):
        return self.before != self.after


class WorkspaceModel:
    """Byte-accurate differential oracle for packed workspace + regions.oil."""

    def __init__(self, *, init_window=INITIAL_WINDOW, stdin=b""):
        self.mem = bytearray(MEM_SIZE)
        self.mem[:len(init_window)] = init_window
        self.stdin = bytes(stdin)
        self.stdin_pos = 0
        self.stdout = bytearray()
        self.capture = None  # None or (cell_start, cap_cells, bytearray)
        self.slots = [_RegionSlot() for _ in range(64)]
        self.generation = 0
        self.active_loans = []
        self.completed_loans = []

    # ---- low-level byte hooks ----

    def _write_bytes(self, addr, data):
        end = addr + len(data)
        assert 0 <= addr <= end <= len(self.mem), (addr, len(data))
        if not data:
            return
        self.mem[addr:end] = data
        for loan in self.active_loans:
            loan.written.update(range(addr, end))

    def _emit_stdout(self, data):
        if self.capture is not None:
            self.capture[2].extend(data)
        else:
            self.stdout.extend(data)

    # ---- loan observation ----

    def begin_loan(self, start, length):
        assert 0 <= start and start + length <= len(self.mem), (start, length)
        rec = _LoanRecord(start, length, bytes(self.mem[start:start + length]), set())
        self.active_loans.append(rec)
        return rec

    def sample_loan(self, rec):
        snap = bytes(self.mem[rec.start:rec.start + rec.length])
        self._emit_stdout(snap)
        return snap

    def end_loan(self, rec):
        assert self.active_loans and self.active_loans[-1] is rec
        self.active_loans.pop()
        rec.after = bytes(self.mem[rec.start:rec.start + rec.length])
        self.completed_loans.append(rec)
        return rec

    # ---- packed workspace primitives ----

    def packed_get(self, addr):
        assert 0 <= addr < len(self.mem), addr
        return self.mem[addr]

    def packed_set(self, addr, byte):
        assert 0 <= byte <= 255, byte
        self._write_bytes(addr, bytes([byte]))
        return byte

    def packed_put_word(self, addr, value):
        assert 0 <= value < (1 << 64), value
        self._write_bytes(addr, value.to_bytes(8, "little"))
        return value

    def put_cell(self, cell_idx, value):
        assert 0 <= value < (1 << 64), value
        self._write_bytes(cell_idx * 8, value.to_bytes(8, "little"))
        return value

    def packed_copy(self, dst, src, count):
        assert 0 <= count and 0 <= src <= src + count <= len(self.mem), (src, count)
        assert 0 <= dst <= dst + count <= len(self.mem), (dst, count)
        if count == 0:
            return 0
        # Snapshot source first to match memmove semantics on overlapping ranges.
        payload = bytes(self.mem[src:src + count])
        self._write_bytes(dst, payload)
        return count

    def packed_read(self, dst, count):
        assert 0 <= dst <= dst + count <= len(self.mem), (dst, count)
        if count == 0:
            return Ok(0)
        avail = self.stdin[self.stdin_pos:self.stdin_pos + count]
        self.stdin_pos += len(avail)
        self._write_bytes(dst, avail)
        return Ok(len(avail))

    def packed_remove(self, start, count, table):
        assert 0 <= start <= start + count <= len(self.mem), (start, count)
        assert 0 <= table <= table + 256 <= len(self.mem), table
        kept = bytearray()
        for b in self.mem[start:start + count]:
            if self.mem[table + b] == 0:
                kept.append(b)
        if kept:
            self._write_bytes(start, bytes(kept))
        return len(kept)

    def slice_put(self, slice_start, slice_len, index, byte):
        if index < 0 or index >= slice_len or byte < 0 or byte > 255:
            return Err(34)
        self._write_bytes(slice_start + index, bytes([byte]))
        return Ok(byte)

    def bytes_to_cells(self, payload, cell_start, capacity):
        if len(payload) > capacity:
            return Err(28)
        for i, b in enumerate(payload):
            self._write_bytes((cell_start + i) * 8, b.to_bytes(8, "little"))
        return Ok(len(payload))

    def capture_begin(self, cell_start, capacity):
        if self.capture is not None:
            return Err(16)
        if cell_start < 0 or capacity < 0 or (cell_start + capacity) * 8 > len(self.mem):
            return Err(22)
        self.capture = (cell_start, capacity, bytearray())
        return Ok(0)

    def write(self, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        self._emit_stdout(data)

    def emit_byte(self, byte):
        self._emit_stdout(bytes([byte & 255]))

    def capture_end(self):
        if self.capture is None:
            return Err(9)
        cell_start, capacity, buf = self.capture
        self.capture = None
        if len(buf) > capacity:
            return Err(28)
        for i, b in enumerate(buf):
            self._write_bytes((cell_start + i) * 8, b.to_bytes(8, "little"))
        return Ok(len(buf))

    def packed_write(self, start, count):
        assert 0 <= start <= start + count <= len(self.mem), (start, count)
        self._emit_stdout(bytes(self.mem[start:start + count]))
        return Ok(count)

    # ---- regions.oil directory semantics ----

    def _fits(self, size, at, count):
        return 0 <= at <= size and 0 <= count <= size - at

    def _issue(self, slot_idx):
        if self.generation >= MAX_GEN:
            return Err(75)
        self.generation += 1
        return Ok((self.generation << 6) | (slot_idx & 63))

    def _zero_range(self, base, size):
        if size > 0:
            self._write_bytes(base, bytes(size))

    def _resolve_view(self, key):
        if key < 64 or key > ((1 << 63) - 1):
            return Err(116)
        slot_idx = key & 63
        slot = self.slots[slot_idx]
        if slot.owner_key == 0:
            return Err(116)
        if key == slot.loan_key:
            return Ok((slot_idx, True))
        if key != slot.owner_key:
            return Err(116)
        if slot.loan_key != 0:
            return Err(16)
        return Ok((slot_idx, False))

    def _resolve_owner(self, key):
        res = self._resolve_view(key)
        if isinstance(res, Err):
            return res
        slot_idx, is_loan = res.value
        if is_loan:
            return Err(1)
        return Ok(slot_idx)

    def _view_bounds(self, slot_idx, is_loan):
        slot = self.slots[slot_idx]
        if is_loan:
            return slot.loan_base, slot.loan_size
        return slot.owner_base, slot.owner_size

    def region_open(self, base, size):
        if size == 0 or not self._fits(REGION_CAPACITY, base, size):
            return Err(22)
        end = base + size
        free_slot = None
        for idx, slot in enumerate(self.slots):
            if slot.owner_key == 0:
                if free_slot is None:
                    free_slot = idx
            else:
                if slot.owner_base < end and base < slot.owner_base + slot.owner_size:
                    return Err(16)
        if free_slot is None:
            return Err(28)
        issued = self._issue(free_slot)
        if isinstance(issued, Err):
            return issued
        self._zero_range(base, size)
        slot = self.slots[free_slot]
        slot.owner_key = issued.value
        slot.owner_base = base
        slot.owner_size = size
        slot.loan_key = 0
        slot.loan_base = 0
        slot.loan_size = 0
        return issued

    def region_borrow(self, owner, at, count):
        res = self._resolve_owner(owner)
        if isinstance(res, Err):
            return res
        slot_idx = res.value
        slot = self.slots[slot_idx]
        if not self._fits(slot.owner_size, at, count):
            return Err(34)
        issued = self._issue(slot_idx)
        if isinstance(issued, Err):
            return issued
        slot.loan_key = issued.value
        slot.loan_base = slot.owner_base + at
        slot.loan_size = count
        return issued

    def region_finish(self, key, body_result):
        view = self._resolve_view(key)
        if isinstance(view, Err):
            release = view
        else:
            slot_idx, is_loan = view.value
            slot = self.slots[slot_idx]
            if is_loan:
                slot.loan_key = 0
            else:
                slot.owner_key = 0
            release = Ok(0)
        if isinstance(release, Err):
            return release
        return body_result

    def _region_replace(self, owner, clear):
        res = self._resolve_owner(owner)
        if isinstance(res, Err):
            return res
        slot_idx = res.value
        issued = self._issue(slot_idx)
        if isinstance(issued, Err):
            return issued
        slot = self.slots[slot_idx]
        if clear:
            self._zero_range(slot.owner_base, slot.owner_size)
        slot.owner_key = issued.value
        return issued

    def region_transfer(self, owner):
        return self._region_replace(owner, False)

    def region_reset(self, owner):
        return self._region_replace(owner, True)

    def region_len(self, key):
        res = self._resolve_view(key)
        if isinstance(res, Err):
            return res
        _, size = self._view_bounds(*res.value)
        return Ok(size)

    def region_get(self, key, at):
        res = self._resolve_view(key)
        if isinstance(res, Err):
            return res
        base, size = self._view_bounds(*res.value)
        if not self._fits(size, at, 1):
            return Err(34)
        return Ok(self.mem[base + at])

    def region_put(self, key, at, byte):
        res = self._resolve_view(key)
        if isinstance(res, Err):
            return res
        base, size = self._view_bounds(*res.value)
        if not self._fits(size, at, 1) or byte < 0 or byte > 255:
            return Err(34)
        self._write_bytes(base + at, bytes([byte]))
        return Ok(byte)

    def region_put32_le(self, key, at, value):
        res = self._resolve_view(key)
        if isinstance(res, Err):
            return res
        base, size = self._view_bounds(*res.value)
        if not self._fits(size, at, 4) or value < 0 or value > 0xFFFFFFFF:
            return Err(34)
        self._write_bytes(base + at, value.to_bytes(4, "little"))
        return Ok(value)

    def region_copy(self, dest, at, source, start, count):
        dres = self._resolve_view(dest)
        if isinstance(dres, Err):
            return dres
        dbase, dsize = self._view_bounds(*dres.value)
        if not self._fits(dsize, at, count):
            return Err(34)
        sres = self._resolve_view(source)
        if isinstance(sres, Err):
            return sres
        sbase, ssize = self._view_bounds(*sres.value)
        if not self._fits(ssize, start, count):
            return Err(34)
        self.packed_copy(dbase + at, sbase + start, count)
        return Ok(count)

    def window(self):
        return bytes(self.mem[:WINDOW])


def self_check():
    """Verify internal consistency of WorkspaceModel before running Oil."""
    # 1. Overlapping packed_copy in both directions (memmove semantics).
    m = WorkspaceModel()
    m.packed_copy(13, 14, 4)
    assert m.mem[13:17] == INITIAL_WINDOW[14:18]
    m2 = WorkspaceModel()
    m2.packed_copy(15, 14, 4)
    assert m2.mem[15:19] == INITIAL_WINDOW[14:18]

    # 2. packed_remove compaction.
    m3 = WorkspaceModel()
    m3.packed_set(64 + INITIAL_WINDOW[12], 1)
    kept = m3.packed_remove(12, 5, 64)
    assert kept == 4 and m3.mem[12:16] == INITIAL_WINDOW[13:17]

    # 3. Capture commit vs overflow writes nothing.
    m4 = WorkspaceModel()
    loan = m4.begin_loan(14, 4)
    assert m4.capture_begin(2, 1) == Ok(0)
    m4.write("!!")
    assert m4.capture_end() == Err(28)
    m4.end_loan(loan)
    assert not loan.overlaps and not loan.mutated

    # 4. Region lifecycle: open, borrow lock, stale loan, reset, transfer, overlap.
    mr = WorkspaceModel()
    r1 = mr.region_open(12, 8)
    assert isinstance(r1, Ok) and mr.mem[12:20] == bytes(8)
    assert mr.region_open(19, 4) == Err(16)  # overlaps [12, 20)
    assert mr.region_put(r1.value, 2, 79) == Ok(79)
    loan_k = mr.region_borrow(r1.value, 2, 4)
    assert isinstance(loan_k, Ok)
    assert mr.region_reset(r1.value) == Err(16)
    assert mr.region_put(r1.value, 0, 1) == Err(16)
    assert mr.region_put(loan_k.value, 0, 35) == Ok(35)
    assert mr.region_finish(loan_k.value, Ok(7)) == Ok(7)
    assert mr.region_get(loan_k.value, 0) == Err(116)
    r2 = mr.region_transfer(r1.value)
    assert isinstance(r2, Ok) and mr.region_get(r1.value, 2) == Err(116)
    assert mr.region_get(r2.value, 2) == Ok(35)
    r3 = mr.region_reset(r2.value)
    assert isinstance(r3, Ok) and mr.region_get(r2.value, 2) == Err(116)
    assert mr.region_get(r3.value, 2) == Ok(0)
    assert mr.region_finish(r3.value, Ok(0)) == Ok(0)
    r4 = mr.region_open(12, 8)
    assert isinstance(r4, Ok) and (r4.value & 63) == (r1.value & 63) and r4.value > r3.value
