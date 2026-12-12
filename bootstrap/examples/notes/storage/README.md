# Durable note storage

[The storage module](../storage.oil) saves one binary record per positive
unsigned 64-bit ID. Include this file before the Oil program that calls it.
The only effects required by the four entry points are `native` and `fs`.

| Call | Success |
| --- | --- |
| `notes_create(id, src, n)` | Creates a new record and returns `ok(n)`. |
| `notes_load(id, dst, cap)` | Copies the complete body and returns `ok(length)`. |
| `notes_update(id, src, n)` | Replaces an existing record and returns `ok(n)`. |
| `notes_delete(id)` | Removes an existing record and returns `ok(0)`. |

All arguments have type `u64`. The result is a checked Oil `result`.
A request body may contain arbitrary bytes, including zeroes, or be empty.
Positions and lengths count **packed bytes**. Each record and caller span
is limited to 65,536 bytes. Spans must fit in the 33,554,432-byte workspace.
The reserved scratch cells 3,000,000 through 3,199,999 correspond to packed
bytes `[24000000, 25600000)`. Keep live application data outside that range.
An empty span may start one byte past the workspace.

A load stages data before publishing it. Failure preserves the destination,
and success leaves all bytes past the returned length unchanged. Writes
preserve the original source. None of these calls allocate from the
immutable string arena.

| Error | Meaning |
| --- | --- |
| `err(2)` | The requested record is missing. |
| `err(17)` | Create encountered an existing name. |
| `err(22)` | Invalid ID, workspace span or nonregular target. |
| `err(27)` | The request exceeds the limit, the destination is too small or the OS file limit intervened. |

Other filesystem errors propagate as Linux errno values.

## Directory ownership and persistence

Start the process with its working directory set to a private, writable
data directory. Give one process exclusive control of that directory and
serialize operations. Each filename is computed locally as `note-`, the
unsigned decimal ID and `.bin`. For example, ID 42 maps to `note-42.bin`.
The HTTP layer must validate incoming IDs before conversion to `u64`.
The storage API accepts no path strings.

The file contains exactly the submitted bytes. The store does not maintain
an in-memory index or a fixed number of record slots. A restarted process
can read the same files, including across Linux x64 and ARM64. Creation is
exclusive. Updates replace regular files by same-directory rename so a
failed write leaves the previous body available. Previous hard links
retain the old contents. Reads, updates and deletes reject symbolic links
and other nonregular targets.

The contract covers reopening committed files after process restart.
Power-loss durability and recovery of incomplete writes after a machine
failure are outside this example's guarantees.

## Verification

Run the following from the Oil repository root on Linux.

```sh
python3 -B bootstrap/examples/notes/storage/verify.py
```

Set `QEMU_AARCH64` to the absolute path of a user-mode emulator on x64
or set `QEMU_X86_64` on ARM64. With an emulator both compilers build both
targets, and the verifier compares executable bytes for each target.
[The test program](test.oil) runs one operation per process while the
[verifier](verify.py) inspects files in private temporary directories.
Checks cover 163 simultaneous records, maximum IDs, binary and empty
bodies, exact workspace boundaries, short destinations, descriptor limits,
symlinks, directories, FIFOs, replacement while a hard link survives,
failed writes under a file-size limit and restart between architectures.
