# Embedded store for Linux

[store.oil](store.oil) is an experimental binary key/value store written
in Oil. A single writer can publish a transaction while other processes
read committed snapshots. The optional [ordered indexes](index.oil)
support exact matches and ranges on numeric fields. The library runs
inside the application and uses its own versioned format. It requires no
external database, library or helper process.

Use a private working directory on a local Linux filesystem. **Reserve
`.oil.init` and `.oil.tmp` for the store.** Serialize operations within
each process. Each process can open one writer or one snapshot at a time.
The default commit covers process termination while Linux and the
filesystem stay up. Power loss can lose a reported success.

## Choose a format

| Writer | Disk version | Row limit | Value limit | Total file limit |
| --- | ---: | ---: | ---: | ---: |
| `store_open(name)` | 1 | 128 | 4,096 bytes | 526,356 bytes |
| `store_open_table(name)` | 2 | 4,096 | 4,096 bytes | 526,356 bytes |

Version 1 keeps the file bytes and capacity rules used by
[Jobs](../jobs/), [Notebook](../../examples/notebook/) and
[Relay](../../examples/relay/). Version 2 shares the same space among
more rows. Budget 16 bytes plus the value length per row, up to 526,336
bytes across the table. For example, 4,096 values of 112 bytes each fit
with 2,048 bytes left. Expanding a value can exhaust the byte budget.
A writer opening the wrong version returns error 74. There is no implicit
conversion. Both formats support `store_snapshot(name)` and ordered indexes.

## Run the examples

[The counter example](examples/counters.oil) stores a count and an enabled
flag per ID in version 1. [The parcel example](examples/parcels.oil) loads
4,096 pickups in one version 2 transaction. A second process reads the
committed file and indexes pickup minute and depot number.

Start at the repository root in Bash with the
[development Linux seeds](../../../docs/releases/v0.4.0-alpha.md).
The v0.3.0 compilers predate directory locking.

```bash
(
  set -eu
  (cd bootstrap && sha256sum --check SHA256SUMS)
  case "$(uname -m)" in
    x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
    aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
    *) exit 1 ;;
  esac
  work=$(mktemp -d)
  src=(bootstrap/lib/store/{store,examples/counters}.oil)
  "$oil" check --json --checked "${src[@]}"
  "$oil" build --checked "${src[@]}" -o "$work/counters"
  src=(bootstrap/lib/store/{store,index,examples/parcels}.oil)
  "$oil" check --json --checked "${src[@]}"
  "$oil" build --checked "${src[@]}" -o "$work/parcels"
  mkdir "$work/data"
  cd "$work/data"
  "$work/counters"
  "$work/counters"
  "$work/parcels" load
  "$work/parcels"
)
```

The counter runs print 41 and 17, then 42 and 17. The disabled row
stays unchanged. The parcel report prints 45 pickups in the first five
minutes, 105522 grams for those pickups and 128 pickups at depot 7,
one number per line. Repeat the report without `load` to take a new
snapshot.

## API

Include `store.oil` before the caller. Reserve packed bytes
`[24000000, 30000000)`, or cells `[3000000, 3750000)`, from program start.
This includes the optional indexes. Keep caller buffers outside this
range. The store consumes no immutable string arena space. Every call
requires `native`. Opening, committing and closing also require `fs`.
Arguments below use `u64` except for the filename, an Oil `bytes` value.
Use a single filename component of 1–255 bytes.

| Call | Successful result |
| --- | --- |
| `store_open(name)` | `ok(0)` after acquiring the directory lock and loading a checked version 1 image or creating an empty one. |
| `store_open_table(name)` | Same writer protocol for version 2. |
| `store_snapshot(name)` | `ok(0)` after reading and validating a committed image of either version, without taking the writer lock. |
| `store_count()` | Number of rows in the current view. |
| `store_key(i)` | `ok(some(key))` in ascending order, starting at zero. `ok(none)` beyond the last row. |
| `store_get(key, dst, cap)` | Copies the whole value to packed byte offset `dst` and returns its length. On failure the destination is unchanged. |
| `store_begin()` | `ok(0)` after saving the previous writer view for rollback. |
| `store_put(key, src, n)` | Inserts or replaces a row with `n` bytes copied from packed byte offset `src`. Returns `n`. |
| `store_delete(key)` | `ok(0)` after removing an existing row. |
| `store_commit()` | `ok(0)` after publishing the entire new image by rename. |
| `store_rollback()` | `ok(0)` after restoring the previous in-memory view. |
| `store_close()` | `ok(0)` after releasing the view and any writer lock it owns. Finish any transaction first. |

These calls return `result` except `store_key`, which returns
`result<option<u64>, u64>` to preserve all key bits. Zero and the maximum
`u64` are legal keys. Values can be empty or include any byte. A successful
empty read returns zero. A missing key gives error 2.

Begin before any mutation. Writer reads and iteration see pending changes.
Inserting or deleting can shift sorted positions. A failed put or delete
leaves earlier changes pending. After a failed `store_commit()` the previous
file remains authoritative and the transaction remains active. Retry or
roll it back. Ending the process loses uncommitted edits. The functions
`store_stage_commit` and `store_published` are internal publication steps.
Applications should use a complete commit operation.

## Synchronized commits

On Linux, include [durable.oil](durable.oil) after `store.oil` and use
`store_commit_durable() -> result<StoreCommit, u64>` in place of
`store_commit()` when a successful save needs both the file and directory
syncs. The writer already holds the required directory lock. Both formats
use this API.

- `err(code)` leaves the transaction active. Retry or roll it back.
- `ok(status)` ends the transaction. The new revision is visible to new
  readers. If `status.synced` is false, surface
  `status.directory_error` and keep the new revision. Rolling back or
  repeating a visible operation would give clients the wrong state.

See the [Linux replacement contract](../../tests/durable/) for the
ordering, filesystem assumptions and simulated failure tests. The first
synchronized commit flushes a full image even if no rows changed.

## Ordered indexes and range queries

Include `index.oil` after `store.oil`. These calls require only `native`.

| Call | Result |
| --- | --- |
| `store_index(slot, offset)` | Binds slot 1–4 to a little-endian `u64` starting at byte `offset` in the value. Returns the indexed row count as a `result`. |
| `store_range(slot, low, high)` | Returns `result<StoreRange, u64>`. Both endpoints are inclusive. Slot 0 always indexes primary keys. |
| `store_range_key(view, i)` | Returns `result<option<u64>, u64>` with the primary key at position `i` in the match, or `ok(none)` past the end. |

Offsets are zero-based, may be unaligned and must be in 0–4088.
A row with fewer than `offset + 8` bytes is absent from that secondary
index. Validate lengths separately if every row must have the field.
Matches are ordered by the field and then by the full unsigned primary
key. Use equal endpoints for an exact match. For example, given an open
parcel snapshot, this function returns the number of pickups at depot 7.

```oil
fn depot_count() -> result needs { native } {
    let indexed = try store_index(2, 8);
    let local = try store_range(2, 7, 7);
    ok(local.count)
}
```

Iterate `i` from zero to `view.count` exclusive and use `store_get` with
each returned key. Treat the other `StoreRange` fields as opaque. After
a successful put, delete, rollback, reopen or change to the slot's
binding, obtain a fresh range. An expired range returns error 116.
A failed edit leaves prior ranges usable.

Bindings last until close or redefinition. Each index is an in-memory
array of row addresses derived from the current view. A stable merge
sort builds it in O(n log n) time. After a mutation or rollback, the next
query of each affected index rebuilds it. Repeated range searches use two
binary searches, followed by constant-time access per matching key.
Batch edits before querying to avoid repeated sorts. The file contains
only the rows and checksum, so a transaction never publishes rows and
index entries independently.

## Errors

| Error | Meaning |
| --- | --- |
| 2 | Missing key, file or secondary index binding. |
| 9 | Closed store or a mutation, commit or rollback outside a transaction. |
| 16 | Writer lock busy, already open, nested begin, close during a transaction or snapshot during initialization. |
| 17 | Temporary file without a committed base, conflicting creation marker or exclusive creation conflict. |
| 22 | Invalid filename, nonregular target, invalid or overlapping caller buffer, bad index slot or offset, invalid range or reversed endpoints. |
| 27 | Length or capacity over 4,096 bytes, short destination or filesystem size limit. |
| 28 | Row limit, encoded byte budget or filesystem space exhausted. |
| 30 | Attempted `store_begin()` on a read-only snapshot. |
| 74 | Wrong format, checksum mismatch, incorrect length, duplicate or unsorted key, or another invalid image. |
| 116 | Stale range. |

Other Linux I/O errors propagate. Caller spans must fit in the 32 MiB
packed workspace.

## Concurrency

Both writer open calls use [`dir_lock()`](../../README.md#private-data-files)
before reading any store files. The nonblocking Linux `flock` covers the
working directory, including other filenames and paths that resolve to the
same directory. Locking the directory keeps the lock valid across renames
and protects the shared replacement temporary. Another writer gets error
16 immediately. A different directory can have its own writer.

Both commit and rollback keep the lock. A failed open releases any lock
it acquired. A failed close with a pending transaction leaves the lock
held. Otherwise close invalidates the store even if closing the descriptor
reports an error. Linux releases the lock on process exit, including
`SIGKILL`. No stale lock file needs removal.

`store_snapshot` reads the whole base through one file descriptor. A
concurrent rename leaves that descriptor attached to the same file, so
the reader obtains the old or new complete image. Reads, iteration and
indexes stay on that image until close. Reopen for newer commits.
Readers never create a file, remove a temporary, recover an interrupted
creation or release a writer's lock. They report error 16 while the
directory contains an initialization marker. If a writer exited during
initial creation, reopen with the matching writer API to recover.

The lock is advisory. All writers must use this protocol. Keep older
applications, unrelated file replacements and untrusted directory
writers away. Do not call `dir_unlock()` directly while a writer is open.
The store needs a filesystem that supports directory locking.

## Format and recovery

Both formats use little-endian integers. The 16-byte header contains the
four ASCII bytes `OILK`, a 32-bit version and a 64-bit row count. Each row
contains a 64-bit key, a 64-bit byte count and precisely that many payload
bytes. Keys must increase strictly. The final four bytes store the
CRC-32/ISO-HDLC of all preceding bytes. Extra bytes are invalid. A complete
file occupies 20–526,356 bytes. The checksum detects accidental damage
and provides no authentication.

In memory, a sorted array points to the compact rows. A lookup takes at
most eight bisections for version 1 and thirteen for version 2. Inserting,
deleting and resizing shift later rows. Beginning a transaction copies
the live rows and their addresses. A default commit rewrites the full
image, including the checksum, using the runtime's same-directory
`file_replace_at`.

The initial writer creates `.oil.init` exclusively, containing the
filename and its terminating zero. Version 2 prefixes the marker with
a slash, which cannot begin a version 1 filename. The writer then creates
the empty image exclusively and removes the marker before returning.
After interruption, reopen with the same name and format. With no base,
a matching marker prefix allows a fresh start. With a base, recovery
requires the full marker and an exact prefix of the 20-byte empty image.
It recreates a short prefix and keeps a complete empty image. A short
file without a marker fails validation.

For later transactions the rename publishes the commit. A writer checks
the published file before discarding even a complete `.oil.tmp`. An invalid
base, a temporary with no base or conflicting initialization files cause
an error and preserve the evidence. Initial creation and `store_commit`
do not call `fsync`.

## Verification and local measurements

Run `bootstrap/lib/store/verify.sh` from the repository root. It checks
the checkout seed hashes, builds with `--checked` for Linux x64 and ARM64,
and runs the native programs. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to execute both targets, compare both compilers' outputs and
reopen each other's files.

[The tests](tests/verify.py) compare both formats and query results with
independent encoders and sorted projections. They cover exact capacity,
variable-length edits, rollback, stale ranges, damaged images, partial
marker, header, row and checksum writes, and a complete temporary left
before rename. They exercise writer exclusion through a directory alias,
descriptor pressure and `SIGKILL`. Two readers hold snapshots across a
commit, then reopen while the writer still owns the lock. Another pair
checks 40 snapshots against 24 successive publications of a 512-row file.

Run `python3 -IB bootstrap/lib/store/tests/benchmark.py NEW.json` to save a
host measurement. [The sample](tests/linux-x64.json) used the verified
v0.3.0 Linux x64 seed (`a65b0962eb2ca961985f5a9b1c867e6a75eaea31`),
`--checked`, CPU 12 on a shared host, and 16 rows of 256 bytes. Each figure
divides the median of ten batches by its operation count. One warmup
batch per operation is excluded.

| Operation | Operations per batch | Microseconds per operation |
| --- | ---: | ---: |
| Indexed get and copy | 16384 | 0.043 |
| Begin, update one row and commit | 32 | 74.866 |
| Open, read one row and close | 32 | 17.480 |
| Start a process, open, read one row, close and exit | 16 | 318.310 |

[Oil](tests/repeat.oil) times the first three batches. These historical
measurements predate the lock and creation marker. Reads validate length,
key and final byte. The Python harness times fresh process launches including
output capture and checks each batch's complete file bytes. These are
warm-cache observations with no synchronization to stable storage.
