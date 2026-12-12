# Bounded byte streams for freestanding Oil

[page.oil](page.oil) supplies the shared workspace layout. Pass it before
the other sources and your caller to a [Linux seed](../../README.md).
Use the functions documented here. The bootstrap compiler shares one
namespace across input files.

## Storage and results

A handle `h` is a caller-selected **cell index**. Reserve the number of
cells returned by the pure `stream_space(capacity)`, eight header cells
plus `ceil(capacity / 8)` cells. Page capacity is 1–33,554,368 bytes.
Keep allocations separate, including padding. Only initialize handles
in storage you own. Protect allocations from unrelated writes and treat
borrowed spans as read-only. All other starts, sizes and positions count
**packed bytes**. Byte 8 starts cell 1. NUL and non-UTF-8 bytes are data.

Arguments are `u64` unless noted. Operations return `result` with
`ok(n)` or a numeric error, except for the indicated accessors. Error 1
means invalid input, including invalid handles, overlapping storage and
requests outside capacity. Error 2 means unexpected EOF. I/O errors
are 256 plus the positive Linux errno. All workspace operations need
`native`. Reading stdin also needs `stdin`.

## Inspect and consume stdin

Add [input.oil](input.oil). Call `stream_input(h, capacity)` once. It
returns the reserved cell count. The reader may read ahead. Give it
exclusive use of stdin until finished. Reinitializing discards unread
bytes. EOF persists until reinitialization.

* `stream_peek(h, minimum)` returns the total unread byte count after
  refilling to at least `minimum`, or a smaller count at EOF. Request
  zero to inspect without reading. The minimum must fit the page.
* `stream_start(h)` and `stream_available(h)` return the current unread
  span as two `u64` values. Reacquire the span after every operation
  that may refill or advance, **even on error**. A refill can compact
  unread bytes and read new bytes before an I/O error. Retry after
  readiness on a nonblocking descriptor.
* `stream_consume(h, size)` advances by exactly `size` buffered bytes and
  returns that count. `stream_offset(h)` reports bytes consumed since
  initialization, saturating at the largest `u64`. All three accessors
  return zero on invalid handles.
* `stream_exact(h, dest, size)` copies exactly `size` bytes to a separate
  packed span and consumes them. The count must fit the page. A short
  final read returns error 2. All errors preserve both the destination
  and the logical input position.

Run `bootstrap/lib/streams/verify.sh` from the repository root on Linux
with Python 3. It builds for x64 and ARM64 and runs the host binaries.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an absolute
emulator path to run both. Tests include the final workspace cell,
overlap rejection, compaction, truncation and a nonblocking pipe.

## Delimited records and fragments

Add [records.oil](records.oil) after input. Both probes need stdin
and return a **raw byte count including the delimiter**, or zero at
EOF. They leave input unconsumed. A delimiter is any byte from 0 to
255. Adjacent delimiters give empty records. There is no extra empty
record after a final delimiter.

* `stream_record(h, delimiter, limit)` looks for a whole record with up
  to `limit` payload bytes. Reserve at least `limit + 1` bytes in the
  page to distinguish an exact fit from excess data. A final nonempty
  record can omit the delimiter. Overlong records return error 3 with
  their prefix still buffered.
* `stream_fragment(h, delimiter)` stops at the delimiter or the end
  of the currently available input. It reads only when no bytes are
  buffered. Process records of arbitrary length this way, including
  after error 3, even with a one-byte page.
* For a successful probe with raw count `n`, use
  `stream_payload(h, n, delimiter)` to get the length without the
  delimiter. If equal to `n`, no delimiter was seen. Process that
  payload at `stream_start(h)` before calling `stream_consume(h, n)`.
  For fragments, keep going until the delimiter or EOF.
