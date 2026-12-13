# Embedded store preview for Linux

[store.oil](store.oil) is an experimental binary key/value store written
in Oil. It runs inside the application with no external library or helper
process. It uses its own versioned format. SQLite files and SQL queries
are unsupported.

Use a dedicated private working directory, a single process and one
serialized stream of operations. **Reserve the filename `.oil.tmp` for the
store.** Recovery removes that file after validating the committed image.
There is no interprocess lock or power-loss durability guarantee.

## Run a typed table

[The counter example](examples/counters.oil) encodes a typed row with a
64-bit ID, a count and an enabled flag. Start at the repository root in
Bash. These sources work with both Linux seeds from
[Oil v0.3.0](../../../docs/releases/v0.3.0.md) and the current checkout.

```bash
(
  set -eu
  case "$(uname -m)" in
    x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
    aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
    *) exit 1 ;;
  esac
  work=$(mktemp -d)
  src=(bootstrap/lib/store/{store,examples/counters}.oil)
  "$oil" check --json --checked "${src[@]}"
  "$oil" build --checked "${src[@]}" -o "$work/counters"
  mkdir "$work/data"
  cd "$work/data"
  "$work/counters"
  "$work/counters"
)
```

The first run prints 41 and 17 on separate lines. The second opens
`counters.kv` and prints 42 and 17. The disabled row stays unchanged.

## API

Include `store.oil` before the caller. Reserve packed bytes
`[24000000, 30000000)`, or cells `[3000000, 3750000)`, from program start.
Keep caller buffers outside this range. No immutable string arena allocation
is needed. Every call requires `native`. Opening and committing also require
`fs`. Arguments use `u64` except for the filename, an Oil `bytes` value.

| Call | Successful result |
| --- | --- |
| `store_open(name)` | `ok(0)` after loading a checked image or creating an empty store when absent. Pass one filename component of 1–255 bytes. |
| `store_count()` | Number of rows in the current view. |
| `store_key(i)` | `ok(some(key))` in ascending order, starting at zero. `ok(none)` beyond the last row. |
| `store_get(key, dst, cap)` | Copies the whole value to packed byte offset `dst` and returns its length. On failure the destination is unchanged. |
| `store_begin()` | `ok(0)` after saving the previous view for rollback. |
| `store_put(key, src, n)` | Inserts or replaces a row with `n` bytes copied from packed byte offset `src`. Returns `n`. |
| `store_delete(key)` | `ok(0)` after removing an existing row. |
| `store_commit()` | `ok(0)` after publishing the entire new image by rename. |
| `store_rollback()` | `ok(0)` after restoring the previous in-memory view. |
| `store_close()` | `ok(0)` after releasing the singleton. Finish any transaction first. |

All calls return `result` except `store_key`, which returns
`result<option<u64>, u64>` to preserve all key bits. Zero and the maximum
`u64` are legal keys. Values can be empty or include any byte. A successful
empty read returns zero. A missing key gives error 2.

Begin before any mutation. Reads and iteration see pending changes.
Inserting or deleting can shift the sorted positions. A failed put or
delete leaves earlier changes pending. After a failed commit the previous
file remains authoritative and the transaction remains active. Roll it
back to discard the edits. Ending the process also loses uncommitted edits.

| Error | Meaning |
| --- | --- |
| 2 | Missing key on get or delete. Filesystem operations can also report a missing file. |
| 9 | Closed store or a mutation, commit or rollback outside a transaction. |
| 16 | Already open, nested begin or close with a pending transaction. |
| 17 | Temporary file without a committed base, or an exclusive creation conflict. |
| 22 | Invalid filename, nonregular target or invalid or overlapping caller buffer. |
| 27 | Length or capacity over 4096 bytes, short destination or filesystem size limit. |
| 28 | All 128 pages occupied on insert, or the filesystem has no space. |
| 74 | Bad magic/version, checksum mismatch, incorrect length, duplicate or unsorted key, or another invalid image. |

Other Linux I/O errors propagate. Replacing an existing key in a full
store succeeds. Caller spans must fit in the 32 MiB packed workspace.

## Format and recovery

All integers in version 1 use little-endian encoding. The 16-byte header
contains the four ASCII bytes `OILK`, a 32-bit version and a 64-bit page
count. Each page contains a 64-bit key, a 64-bit byte count and precisely
that many payload bytes. Keys must increase strictly. The final four bytes
store the CRC-32/ISO-HDLC of all preceding bytes. Extra bytes are invalid.
A complete file occupies 20–526356 bytes. The checksum detects accidental
damage and provides no authentication.

In memory, the store expands each page to 4112 bytes. The sorted pages
form a clustered index. A lookup takes at most eight bisections. Inserting
and deleting shift later pages. Beginning a transaction copies all live
pages. A commit rewrites the full compact image, including its checksum,
using the runtime's same-directory `file_replace_at`.

After a process interruption, opening validates the published file before
discarding even a complete temporary. An invalid base or a temporary with
no base fails closed and leaves the evidence in place. The initial creation
uses `file_write_new_at`. An interruption during this first creation can
leave a short file that requires manual intervention. Never share the
directory with another writer or with other users of the runtime's
replacement temporary. The Linux v0.3.0 runtime has no file or directory
`fsync` or advisory locking operation. The restart tests cover process
exit while Linux and the filesystem stay up. A machine failure can lose
a reported success.

## Verification and local measurements

Run `bootstrap/lib/store/verify.sh` from the repository root. It checks
the checkout seed hashes, builds with `--checked` for Linux x64 and ARM64,
and runs the native programs. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to execute both targets, compare both compilers' outputs and
reopen each other's files. [The tests](tests/verify.py) compare against
an independent encoder, inject malformed but checksummed images, fill all
pages, and interrupt commits with Linux file-size limits. They cover
rollback, process exit before and after publication, partial header, page
and checksum writes, and a complete temporary left before rename.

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

[Oil](tests/repeat.oil) times the first three batches. Reads validate length,
key and final byte. The Python harness times fresh process launches including
output capture and checks each batch's complete file bytes. These are
warm-cache observations with no synchronization to stable storage.
