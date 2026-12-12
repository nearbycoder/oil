# Application files in a trusted directory

Use [files.oil](files.oil) with the [Linux bootstrap compiler](../../README.md)
to read a regular file or create a new one. The application chooses an
existing, trusted directory. A caller can supply a single filename.

**Keep the directory tree and its contents under trusted control.** These
helpers check filenames without providing a sandbox. The base is used as
given and may include relative components or links. Reads check the final
entry with `file_info(path, work, false)` before calling `file_read`. An
entry can change between those calls. The check rejects an observed
symlink, directory or other non-regular entry but cannot prevent a symlink
race, hard links or changes to the base. Avoid concurrent changes.

## Example

[copy.oil](copy.oil) copies up to 65,536 bytes between names in one
directory. From the repository root on Linux x64, run the following.
On ARM64 substitute `oil-linux-arm64`.

```sh
cd bootstrap/lib/files
d=$(mktemp -d)
../../seeds/oil-linux-x64 build files.oil copy.oil -o "$d/copy"
mkdir "$d/data"
printf 'A\000\377Z\000' >"$d/data/input"
"$d/copy" "$d/data" input output
cmp "$d/data/input" "$d/data/output"
```

The command prints `5`. A second copy to `output` exits 1 with
`destination already exists` and preserves the file.

## Calls

Include `files.oil` before the caller. Both I/O functions return
`result<u64, FileError>` and require `needs { native, fs }`. Use `try`
to propagate a failure or match the variants as in the example.

| Call | Behavior |
| --- | --- |
| `files_leaf(name)` | Pure boolean. Accepts 1–255 ASCII letters, digits, dots, underscores and hyphens, excluding `.` and `..`. Dotfiles are allowed. |
| `files_workspace()` | Pure size of the scratch reservation, 4,095 cells. |
| `files_read(base, name, work, start, capacity)` | Reads the complete file, returning its byte count. Exact fits and empty files succeed. Discard destination cells on error because they may contain partial data. |
| `files_create(base, name, work, start, count)` | Exclusively creates a file with the low byte of each source cell. Returns the byte count. A zero count creates an empty file. |

`base` and `name` are NUL-free Oil `bytes`. Both functions validate the
name, preserve the base verbatim and insert `/` when the base lacks a
trailing slash. Creation uses `file_write_new`, with mode 0600 subject to
umask. Existing entries, including dangling symlinks, are never replaced.
A write or close error may leave a partial new file.

All other arguments count **cells**. Reserve `files_workspace()` cells
starting at `work`, separate from the data beginning at `start`. Data
uses one cell per byte, including zero and 255. Both reservations must fit
within 4,194,304 cells. Empty data may start at the end. Scratch can be
reused after each call.

Every successfully built path spends its length plus one byte from the
[immutable string arena](../../README.md#stable-strings-from-input), even if
a later filesystem operation fails. This 8 MiB arena is shared and has no
release operation. Both bounds and arena space are checked before copying.
For repeated access to a fixed file, passing a constant path to the
underlying builtins avoids this per-call allocation.

## Errors

| `FileError` variant | Meaning |
| --- | --- |
| `InvalidPath(text)` | The rejected leaf, or the base for an empty base or a joined path over 4,095 bytes |
| `Workspace(at)` | Invalid scratch start, or data start for an invalid or overlapping data range |
| `ArenaFull(required)` | Missing room for the complete path, including its terminator. Payload counts total bytes needed. |
| `NotRegular(mode)` | Final entry's observed Linux file mode |
| `Missing(2)` | Missing file or directory |
| `Exists(17)` | Destination already exists |
| `TooLarge(27)` | File exceeds read capacity or a filesystem size limit |
| `Io(code)` | Other positive Linux errno |

## Verification

Run `bootstrap/lib/files/verify.sh` from the repository root. The runner
builds for Linux x64 and ARM64 and runs the host [tests](tests.oil) and
example in fresh directories. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to an absolute emulator path to run the other target too.
Tests cover all byte values, refusal of traversal and links, exclusive
creation, typed errors, effect checking, path limits, workspace overlap,
and exhaustion of the immutable arena.
