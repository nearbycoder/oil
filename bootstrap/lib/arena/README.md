# A bounded byte arena for freestanding Oil

Use this library when a binary parser, response builder or frame pipeline
needs a fixed memory budget and short-lived scratch buffers. Callers supply
the workspace. All allocation and byte operations run in Oil with the
[self-hosted compiler](../../README.md). There is no heap, host adapter or
external library. [api.txt](api.txt) lists the checked public signatures
in source order.

## Run the examples

From the repository root on Linux x64, use Bash to compile the examples.
Choose `oil-linux-arm64` on ARM64.

```bash
cd bootstrap/lib/arena
d=$(mktemp -d)
oil=../../seeds/oil-linux-x64
flags=(--must-use --strict-borrows)
lib=(arena.oil buffer.oil io.oil)
"$oil" build "${flags[@]}" "${lib[@]}" examples/manifest.oil -o "$d/manifest"
"$d/manifest"
"$oil" build "${flags[@]}" "${lib[@]}" examples/hex.oil -o "$d/hex"
printf '\000V\377abc' | "$d/hex"
```

The [manifest builder](examples/manifest.oil) snapshots a path, changes
its extension and appends it to the durable output before rewinding each
temporary scope. The [stream encoder](examples/hex.oil) prints
`0056ff616263` and a newline for this input. It reuses two buffers across
reads, including for files larger than the entire workspace.

## Budget and ownership

1. Choose the peak number of simultaneously live buffers **and marks**.
   Each consumes one descriptor. The limit is 16,383.
2. Sum the capacities in **bytes**, including spare room and any
   [alignment padding](#alignment). Use
   `arena_size(slots, capacity)` to get the required number of 64-bit
   **cells**. The layout takes `6 + 4 × slots + ceil(capacity / 8)` cells.
   For example, three slots and 160 bytes require 38 cells.
3. Call `arena_new(start, cells, slots)` and match its result. The
   `ok(a)` arm carries the arena handle. The supplied span must lie in
   [0, 4194304), with at least one payload cell. All space following the
   header and descriptor table becomes packed byte capacity. Rounding to
   cells can add up to seven spare bytes.
4. Call `arena_alloc(a, capacity)` for a positive byte reservation.
   Success returns a buffer handle `h` with length zero. By default,
   reservations are consecutive and may start at any byte alignment.
   The largest single buffer is 33,554,352 bytes
   when using the whole workspace and one descriptor.

**Give each root an exclusively owned region.** The first cell must be
zero on first use. Independent roots have no global registry. Callers
must keep their spans disjoint from one another, other workspace users
and direct `cell` or `packed_*` writes. Use a single caller at a time.
Handles are ordinary `u64` values. The API validates ownership and lifetime
at runtime. Keep leading-underscore helpers private by convention.

## Alignment

Use `arena_alloc_aligned(a, capacity, alignment)` to start a buffer on a
multiple of `alignment` bytes from the start of the **packed workspace**.
The alignment must be a power of two from 1 through 33,554,432. Alignment
1 is equivalent to `arena_alloc`. The allocator skips up to `alignment - 1`
bytes before the buffer. This prefix costs no extra descriptor and is
outside the requested capacity. The new buffer still has length zero.
Failure leaves the cursor, descriptors and generation unchanged.

`arena_padding(a, alignment)` returns the exact prefix for the next
allocation, even if there is no room left. It accounts for the arena's
base cell, its metadata and prior reservations. For example, after a
three-byte allocation in a fresh arena, an eight-byte alignment needs
five bytes of padding. Calling `arena_alloc_aligned(a, 16, 8)` then
uses 21 bytes in total. Freeing it restores all 21 bytes.

For a file or wire format, use `buf_pad_to(a, h, alignment, fill)` to round
the **buffer length** up to a multiple of the alignment. The appended
bytes are initialized, visible and included in writes. For example,
padding `"Oil"` to four bytes with fill 0 appends one zero byte, regardless
of the buffer's workspace position. Repeating the call leaves the length
at four. The same alignment limits apply. Invalid fill bytes and requests
exceeding the buffer's capacity fail before any data changes.

## Lifetimes

* `arena_remaining(a)` counts unreserved payload bytes.
  `arena_slots_left(a)` counts free descriptors.
* `arena_mark(a)` reserves one descriptor and no payload. Save the
  returned marker. `arena_rewind(a, marker)` consumes that mark and every
  buffer or nested mark created after it. It returns the number of
  reserved bytes released, including padding. Earlier buffers keep any
  edits made to them since the mark.
* `arena_free(a, h)` releases the newest buffer and returns its capacity
  plus any alignment prefix.
  A newer buffer or mark blocks individual release. `buf_reserve(a, h, n)`
  changes the newest buffer's capacity to exactly n without moving it
  or changing its prefix.
  It returns the new capacity. Keep n positive and at least the live length.
* `arena_reset(a)` discards all descriptors and returns their reserved
  byte count. `arena_close(a)` invalidates the owner and returns zero.
  Preserve the first cell across reopen operations. It records the last
  generation so old handles cannot revive when the same storage is reused.
* `arena_check(a)` checks all live records in linear time and returns
  their count, including marks. Normal lookup checks the owner, stack
  top, requested descriptor and adjacent bounds in constant time.

Each handle encodes the owner base in 22 bits, a one-based descriptor
index in 14 bits and a generation in 27 bits. The owner uses index zero.
Creating an owner, buffer or mark consumes one generation. The counter
stops at 134,217,727 instead of wrapping. Rewinds, resets and frees
do not replenish it. Use `buf_clear` to reuse buffers in long-running
loops. Clearing and releasing hide old data from checked reads without
securely erasing it. Overwriting control cells can defeat lifetime checks.

## Buffer operations

All offsets and counts are byte-based relative to the buffer. A span
covers [start, start + count). Empty spans may start at the live end.
The library checks sizes before changing a buffer. Bytes range from
0 to 255, including embedded zeroes.

| Call | Success |
| --- | --- |
| `buf_len(a,h)`, `buf_capacity(a,h)`, `buf_remaining(a,h)` | Initialized, reserved or still unused bytes in this buffer |
| `buf_get(a,h,i)`, `buf_set(a,h,i,byte)` | Read or store and return one initialized byte |
| `buf_push(a,h,byte)`, `buf_append(a,h,text)` | Append a byte or short Oil string and return the new length |
| `buf_resize(a,h,n,fill)` | Set length within the reservation, filling any newly visible bytes. Return n |
| `buf_pad_to(a,h,alignment,fill)` | Append fill bytes up to the next aligned length, returning the resulting length |
| `buf_clear(a,h)` | Return zero after resetting length without releasing capacity |
| `buf_fill(a,h,start,count,byte)` | Replace initialized bytes and return count |
| `buf_copy(a,dest,at,source,start,count)` | Overwrite an initialized range with overlap-safe copying. Return count |
| `buf_extend(a,dest,source,start,count)` | Append a range, including from the same buffer. Return the new length |
| `buf_snapshot(a,h,start,count,capacity)` | Return an independent new buffer containing a copy of the range |
| `buf_edit(a,h,start,count,text)` | Replace the span with short text and shift the suffix. Return the new length |
| `buf_find(a,h,start,count,byte)` | First matching offset relative to h, or start + count on a miss |
| `buf_count(a,h,start,count,byte)` | Number of matching bytes |

String operations use the seed's `byte_or` accessor, which can rescan the
input from its start. Prefer packed buffer copies and streaming for large
binary data.

## I/O and errors

All public functions return `result` except `arena_error(code)`, which
returns a message as `bytes`. The size planner and error lookup are pure.
Other functions require `native`. The two calls in [io.oil](io.oil) add
stream effects.

* `buf_read(a,h,count)` also needs `stdin`. A positive requested count
  must fit in the remaining reservation before the call consumes input.
  One read appends up to count bytes. `ok(n)` gives the actual count,
  possibly short. `ok(0)` means EOF.
* `buf_write(a,h,start,count)` also needs `stdout`. The function retries
  short writes and returns count on success. A stream error may have
  emitted a prefix.

| Error | Meaning |
| --- | --- |
| 1 | Invalid layout, size, alignment or zero-byte read |
| 2 | Invalid owner, header or stack top |
| 3 | Insufficient byte capacity or descriptor space |
| 4 | Foreign, stale, wrong-kind or inconsistent handle |
| 5 | Byte outside 0–255 or range outside initialized bytes |
| 6 | A newer mark or buffer blocks free or capacity change |
| 7 | Generation limit reached |
| 8 | First control cell occupied |
| 4096 + errno | Linux read or write failure |
| 65536 + slot | First inconsistent one-based slot reported by `arena_check` |

## Verification

Run [verify.sh](verify.sh) from this directory. It checks and builds the
complete library with each test program and example using
`--must-use --strict-borrows`. It builds both Linux targets and runs the
host suite. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run
the other seed and suite and compare both compilers' generated binaries
byte for byte. The suite includes a
[16,384-step independent reference model](tests/model.oil), [alignment and
rewind cases](tests/alignment.oil), full-workspace and descriptor limits,
malformed metadata, closed descriptors, short reads, both examples,
public API drift, invalid effect/type calls and discarded results from
`buf_snapshot` and `buf_read`.
