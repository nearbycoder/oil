# Single-component file operations

These [freestanding Oil](../../README.md) calls accept a filename built in
workspace cells. Use them in a **private current directory with a single
writer**. The caller controls that directory. Checking a path and
opening, replacing or removing it are separate system calls. Concurrent
renames or untrusted directory writers can invalidate the check.

## Contract

All arguments are `u64`. Each call returns `result` and requires
`needs { native, fs }`. Success returns `ok(n)`. Failure returns a positive
Linux error number in `err(code)`.

| Call | Success |
| --- | --- |
| `file_read_at(path_start, start, capacity)` | Read the complete regular file into cells. Return the length. |
| `file_write_new_at(path_start, start, count)` | Create a new file exclusively and write count bytes. Return count. |
| `file_replace_at(path_start, start, count)` | Replace an existing regular file with a newly written file. Return count. |
| `file_remove_at(path_start)` | Unlink the name of an existing regular file. Return zero. |

The filename occupies one byte per cell, followed by a cell containing
zero. The first zero ends the name. Later cells are ignored. Use 1–255
nonzero bytes, each at most 255. Slash, `.`, `..`, the empty name and a
name running off the workspace return error 22. A 256th nonzero byte
returns error 36. Dotfiles, spaces and UTF-8 byte sequences are valid.

All data positions and counts refer to cells in [0, 4194304). A
zero-length data range may start at 4194304. An invalid range returns
error 22 before opening or modifying a file. The compiler copies the name
onto the stack before processing the data, so a read may overwrite the
original filename cells. Each input byte replaces a whole output cell
with a value in 0–255. Writes take the low byte of each input cell.
Embedded zeroes in the data are preserved. On a failed read, discard the
destination range, which may hold a partial prefix. An exact fit succeeds.
Any additional byte gives error 27, including for a nonempty file with
zero capacity.

## Filesystem behavior

* Read, replace and remove use `newfstatat` with
  `AT_SYMLINK_NOFOLLOW`. Missing names return error 2. Symbolic links,
  directories, FIFOs and other nonregular entries return error 22. Reads
  additionally open with `O_NOFOLLOW` and `O_NONBLOCK`.
* Creation uses `O_CREAT | O_EXCL`. Existing entries, including dangling
  symlinks, return error 17. The newly created file is visible during
  writing. A failed write or close triggers an attempt to unlink that
  new file. The function reports the original error.
* Replacement creates `.oil.tmp` exclusively in the same directory, or
  `.oil.tm2` when the target itself is `.oil.tmp`. Keep those names free.
  An existing temporary entry is left untouched and the call returns
  error 17. Only after writing and closing successfully does
  `renameat` publish the new file. A write, close or rename failure
  triggers cleanup. The existing target remains in place on failure.
* Both creation and replacement use mode 0600 subject to the process
  umask. Replacement installs a new inode. Other hard links and open
  descriptors keep the old contents. The old metadata is not copied.
  Removing one name leaves other hard links intact.
* Atomic replacement concerns visibility. The implementation makes no
  crash-durability guarantee and does not call `fsync`. Abrupt termination
  or failed cleanup may leave a partial create or a temporary file.

## Verification

Run `python3 bootstrap/tests/components/verify.py` from the repository
root. The [runner](verify.py) builds [the Oil probe](probe.oil) for Linux
x64 and ARM64 in a temporary directory. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to execute both seeds, compare each target image
byte for byte and run the same cases on both architectures.

Coverage includes the full workspace, an overlapping filename, exact
page boundaries, invalid names and ranges, stale temporary files, links,
FIFOs, descriptor pressure and compiler diagnostics. A 127-byte file
limit with `SIGXFSZ` ignored forces a partial write followed by an error.
The runner checks that the partial create disappears and that an old
file survives a failed replacement.
