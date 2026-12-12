# A typed notebook in freestanding Oil

[The store](store.oil) adds a note limit and typed errors to the
[existing file API](../storage/README.md). A `Notebook` tracks the number
of notes, their total body bytes and the configured limit. Each successful
mutation returns a new value. [The CLI](main.oil) runs one command per
process. [The session example](session.oil) threads the state through
multiple requests in one process. Both run without a C host or libraries.

## Build and try it

Run in Bash from the repository root on Linux x64 or ARM64. Build the
compiler from current source first for immutable record updates.

```bash
set -euo pipefail
cd bootstrap/examples/notes/typed
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
out=$(mktemp -d)
mkdir -m 700 "$out/data"
../../../seeds/oil-"$target" build ../../../oil.oil -o "$out/oil" --target "$target"
"$out/oil" build ../storage.oil store.oil main.oil -o "$out/notes" --target "$target"
(
    cd "$out/data"
    printf 'draft' | ../notes create 42
    printf 'revised\n' | ../notes update 42
    ../notes get 42
    ../notes stats
    ../notes delete 42
)
```

Expect `1 5`, `1 8`, `revised`, `1 8` and `0 0` on separate lines.
Writes and `stats` print the count and total bytes. `get` writes only the
saved bytes, including any NULs, with no added newline. `create` and
`update` read through EOF or the first excess byte. A rejected request
exits 1. Usage, invalid storage and I/O failures exit 2.

## Carry state between requests

Open a private directory with `book_open(limit)` once at startup. The
limit is 1–64 notes, with 64 used by the CLI. Opening validates names,
regular file types and lengths, then reconstructs the count and total
from file metadata. There is no separate index to synchronize. Each file
is `note-<id>.bin` and contains exactly the binary body. This is the
[notes server's format](../README.md) for nonempty notes.

| Operation | Successful result |
| --- | --- |
| `book_id(start, n)` | A positive `u64` from a packed decimal path segment, without leading zeroes |
| `book_open(limit)` | A `Notebook` for the current directory |
| `book_create(book, id, src, n)` | New count and total after exclusive creation |
| `book_update(book, id, src, n)` | Same count and limit with the revised total |
| `book_delete(book, id)` | Reduced count and total, freeing one slot |
| `book_read(id, dst)` | A `Note` with `id` and `size`, with the body copied to `dst` |

All operations return `result<T, NoteError>`. The ID parser needs
`native`. File operations need `native, fs`. Positions count packed
bytes. Supply 1–65,536 body bytes for a write and a full 65,536-byte
destination for a read. Keep caller buffers outside the file module's
reserved range `[24000000, 25600000)` in the 33,554,432-byte workspace.
The directory listing and metadata share that scratch space.

For example, the update path looks up the old length, then checks
persistence before computing the next state.

```oil
let old = try book_existing(book, id);
let saved = try book_write(id, src, n, false);
ok(Notebook(total: wrap_add(wrap_sub(book.total, old), saved), ..book))
```

Keep the old value on failure. On success, pass the returned notebook to
the next operation. Earlier values preserve their metadata only. They
cannot restore old file contents or be reused as current state.

## Using this in a notes server

A future handler can parse the digits after `/notes/` with `book_id`,
pass the decoded request body directly to create or update, and read
into the existing response buffer at packed byte 4,194,304 for GET or
HEAD. Serialize requests and install the successful state **before**
sending a reply. A client disconnect can leave a committed change in
place. The current HTTP server is unchanged.

| Error and detail | Suggested HTTP response |
| --- | --- |
| `BadId(offset)` | 404 for a malformed path |
| `BadBody(length)` | 400 for empty input or 413 above 65,536 |
| `Duplicate(id)` | 409, even at capacity or with an empty POST |
| `Missing(id)` | 404, including an empty PUT for an absent note |
| `Capacity(limit)` | 507 when a new ID would exceed the quota |
| `BadSpan(start)`, `InvalidStore(id)`, `Io(errno)` | 500, with details kept in server logs |

A private working directory must have one owner and contain only valid
note files. Opening rejects malformed names (`InvalidStore(0)`), empty or
oversized files, symlinks and other nonregular entries. An excess count
or a listing larger than `31 * limit` bytes yields `Capacity`. Updates
use same-directory replacement. Completed writes survive a process
restart. Concurrent writers, recovery after interrupted writes and
power-loss durability are outside this example's guarantees.

## Verify

Run `python3 -B bootstrap/examples/notes/typed/verify.py` from the
repository root. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to
the user-mode emulator path to execute both targets. The verifier builds
fresh compilers in a temporary directory and compares both compilers'
output for each target when an emulator is present. It checks immutable
state, full-width IDs, binary data, slot reuse, malformed directories,
failed writes under a file-size limit and restarts across architectures.
