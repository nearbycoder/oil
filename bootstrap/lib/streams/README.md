# Bounded byte streams for freestanding Oil

[page.oil](page.oil) supplies the shared workspace layout. Pass it before
the other sources and your caller to a [Linux seed](../../README.md).
Use the functions documented here. The bootstrap compiler shares one
namespace across input files.

## Bulk input

[bulk.oil](bulk.oil) also works on its own. The five commands `owc`,
`ohead`, `otail`, `ocut` and `otr` use
`bulk_read(start, requested, slot) -> result needs { native, stdin }`.
Pass a packed byte offset, maximum byte count and a separate, initially
zero cell index for scheduling state. The commands reserve cell 50.
Invalid or overlapping ranges return `err(22)` before consuming any input.

Each call performs one `packed_read`. A short read of at most 4 KiB
requests a voluntary yield before the next read so a writer sharing
the CPU can make progress. If the next read is still small, the reader
skips 15 hints before trying again. A full read, a larger chunk, EOF or
an I/O error clears the state. The caller can flush output immediately
after each read. The helper never waits for a full buffer.

## Pack and unpack path lists

These examples convert between NUL-separated paths and frames with a
four-byte big-endian length. Build them from the repository root in
Bash on Linux.

```bash
cd bootstrap/lib/streams
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
lib=(page.oil input.oil output.oil frames.oil examples/io.oil)
"$oil" build "${lib[@]}" records.oil batch.oil examples/pack.oil -o "$d/pack"
"$oil" build "${lib[@]}" examples/unpack.oil -o "$d/unpack"
printf 'a b\0c\nd\0' > "$d/paths"
"$d/pack" < "$d/paths" | "$d/unpack" | cmp "$d/paths" -
```

[Pack](examples/pack.oil) groups up to 256 records or 65,537 raw
bytes per batch. [Unpack](examples/unpack.oil) adds a NUL after every
payload, even when the original final record lacked a delimiter.
Both preserve empty paths, newlines and non-UTF-8 bytes. Payloads are
limited to 65,536 bytes each. Unpack rejects embedded NULs that would
change path boundaries. A malformed record flushes earlier completed
output and reports its zero-based byte position on stderr with exit 2.

## Storage and results

A handle `h` is a caller-selected **cell index**. Reserve the number of
cells returned by the pure `stream_space(capacity)`, eight header cells
plus `ceil(capacity / 8)` cells. Page capacity is 1–33,554,368 bytes.
Keep allocations separate, including padding. Only initialize handles
in storage you own. Protect allocations from unrelated writes and treat
borrowed spans as read-only. Unless marked as cells, offsets and sizes count
**packed bytes**. Byte 8 starts cell 1. NUL and non-UTF-8 bytes are data.

Arguments are `u64` unless noted. Operations return `result` with
`ok(n)` or a numeric error, except for the indicated accessors. Error 1
means invalid input, including invalid handles, overlapping storage and
requests outside capacity. Error 2 means unexpected EOF. Error 3
means the record or frame exceeds a limit. I/O errors are 256 plus
the positive Linux errno. All workspace operations need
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

## Multi-byte binary delimiters

Add [patterns.oil](patterns.oil) after input. Use this instead of the
byte scanner for a sequence such as CRLF or a binary marker with
overlapping prefixes.

1. Reserve `3 + size` cells at `p`, separate from the reader. Call
   `stream_pattern(p, start, size)` to copy a nonempty packed pattern
   from outside the allocation and build a Knuth–Morris–Pratt prefix
   table. Success returns its total cell count. The source may now be
   reused. Protect the table throughout its lifetime.
2. `stream_match(h, p, limit)` needs stdin. Reserve page capacity for
   `limit + size`. The result is the raw record length including the
   first complete delimiter, zero at EOF or error 3 above the payload
   limit. Nothing is consumed. An incomplete delimiter at EOF counts as
   data. A search runs in linear time even for repeated prefixes.
   Retrying a partial read starts a fresh search of buffered input.
3. On success, `stream_matched(p)` returns a boolean indicating whether
   the record ended in the delimiter. Subtract `size` from the raw count
   only when true. This flag remains meaningful until the next search
   with the pattern. Process the payload at `stream_start(h)`, then
   pass the raw count to `stream_consume`.

## Batches without copying records

Add [batch.oil](batch.oil) after input and records. Call
`stream_batch(h, delimiter, ends, max_count, budget)` with stdin. It
returns the number of complete byte-delimited records ready for use,
up to `max_count`, or zero at EOF. The last record may be unterminated.
`budget` counts raw bytes **including** delimiters. Both limits must
be positive. Reserve a reader page of at least `budget + 1` bytes.

Reserve a separate table of `max_count + 1` **cells** starting at
`ends`. On success with count `k`, the first entry is zero. Record
`i` begins at `stream_start(h) + cell(ends + i)` and ends just before
`stream_start(h) + cell(ends + i + 1)`. Process all records before
calling `stream_consume(h, cell(ends + k))`. On error, disregard the
table. No probe advances the reader.

This call may wait for enough input to decide whether the next record
fits. A record crossing the budget stays unread. Error 3 means the very
first record already exceeds the budget. On nonblocking stdin a would-block
condition returns any complete records so far, or error 267 when none
are ready. Other I/O errors fail the probe.

## Buffered stdout

Add [output.oil](output.oil) after page. Call
`stream_output(h, capacity)` once on a separate allocation. It returns
the reserved cell count. The following operations need stdout.

* `stream_byte(h, byte)` appends a byte in 0–255 and returns one.
* `stream_send(h, start, size)` accepts a separate packed span and
  returns its length. After success the source can be reused. Appends
  flush earlier bytes as needed. Spans larger than the page bypass it
  after flushing.
* `stream_flush(h)` writes queued bytes and returns how many. Call this
  explicitly at the end and before mixing output with other operations
  on stdout.

Validation errors precede any flush. A write failure may have emitted
a prefix. The writer drops its queue and returns the same error on
every subsequent valid operation to avoid replaying bytes. Use blocking
stdout for reliable delivery. The `u64` accessors `stream_pending(h)`
and `stream_sent(h)` report queued bytes and successfully completed
writes in bytes, respectively. Both return zero on invalid handles.
The latter counter saturates at the largest `u64` and excludes any
partial prefix from a failed write.

## Length-prefixed frames

Add [frames.oil](frames.oil) after input and output. Each frame starts
with a four-byte unsigned big-endian payload length. Payloads can contain
any bytes, including NUL.

* `stream_frame(h, limit)` needs stdin and a page of at least
  `4 + limit` bytes. It returns zero at clean EOF, or the entire wire
  length including the header. Four means an empty frame. On success,
  read the payload at `stream_start(h) + 4`, then consume the wire length.
  A truncated header or body gives error 2. An advertised length above
  the limit gives error 3 immediately after inspecting the header.
  Neither failure consumes input.
* `stream_write_frame(h, start, size)` needs stdout. The writer page
  must fit the four-byte header. Pass a separate packed payload span
  and receive the entire wire length on success. Validation errors
  precede any writes. Flush explicitly after the final frame.

## Verification

Run `bootstrap/lib/streams/verify.sh` from the repository root on Linux
with Python 3.10 or newer. It builds for x64 and ARM64 and runs the
host binaries. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to
an absolute emulator path to run both and compare the images emitted
by both seeds. Tests compare against Python
byte splitting and big-endian packing, force short reads and writes
using nonblocking pipes and exercise `/dev/full` and workspace limits.
