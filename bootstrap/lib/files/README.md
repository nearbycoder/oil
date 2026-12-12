# Application files in a trusted directory

Use [files.oil](files.oil) with the [Linux bootstrap compiler](../../README.md)
to read, fold or create a regular file. Add [text.oil](text.oil) for
immutable UTF-8 text. The application chooses an existing, trusted
directory. A caller can supply a single filename.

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

Include `files.oil` before the caller. Its I/O functions return
`result<u64, FileError>` and require `needs { native, fs }`. Use `try`
to propagate a failure or match the variants as in the example.

| Call | Behavior |
| --- | --- |
| `files_leaf(name)` | Pure boolean. Accepts 1–255 ASCII letters, digits, dots, underscores and hyphens, excluding `.` and `..`. Dotfiles are allowed. |
| `files_workspace()` | Pure size of the scratch reservation, 4,095 cells. |
| `files_read(base, name, work, start, capacity)` | Reads the complete file, returning its byte count. Exact fits and empty files succeed. Discard destination cells on error because they may contain partial data. |
| `files_fold(base, name, work, start, capacity, initial, step)` | Calls `step(state, byte)` in file order after a successful read and close. Returns the final state, or `initial` for an empty file. |
| `files_create(base, name, work, start, count)` | Exclusively creates a file with the low byte of each source cell. Returns the byte count. A zero count creates an empty file. |

`base` and `name` are NUL-free Oil `bytes`. The helpers validate the
name, preserve the base verbatim and insert `/` when the base lacks a
trailing slash. Creation uses `file_write_new`, with mode 0600 subject to
umask. Existing entries, including dangling symlinks, are never replaced.
A write or close error may leave a partial new file.

Measure `work`, `start`, `capacity` and `count` in **cells**. Reserve
`files_workspace()` cells starting at `work`, separate from the data at `start`. Data
uses one cell per byte, including zero and 255. Both reservations must fit
within 4,194,304 cells. Empty data may start at the end. Placing scratch
at either end leaves room for **4,190,209 bytes** of file data.

The Linux file builtins read whole files. They expose no independent
regular-file stream handle. These helpers leave stdin alone and use
[`file_read`](../../README.md#recoverable-input-and-process-status), which
closes its descriptor on success and failure. A file over capacity
fails before any callback or text decoding. You can reuse both
reservations immediately after a fold or text read, including on error.

Every successfully built path spends its length plus one byte from the
[immutable string arena](../../README.md#stable-strings-from-input), even if
a later filesystem operation fails. This 8 MiB arena is shared and has no
release operation. Both bounds and arena space are checked before copying.
For repeated access to a fixed file, passing a constant path to the
underlying builtins avoids this per-call allocation.

## Binary fold

Pass a [pure callback](../../tests/callbacks/) of type
`fn(u64, u64) -> u64`. It receives the full 64-bit state and one byte
by value, including zero or 255. For example, count NULs in a file of
at most 65,536 bytes with the following functions.

```oil
fn count_zero(state: u64, value: u64) -> u64 {
    if value == 0 { wrap_add(state, 1) } else { state }
}

fn zeros(base: bytes, name: bytes) -> result<u64, FileError> needs { native, fs } {
    files_fold(base, name, 0, files_workspace(), 65536, 0, count_zero)
}
```

## Checked UTF-8 text

From this directory, include `files.oil`, [the codec](../utf8/codec.oil),
[the validator](../utf8/validate.oil) and [text.oil](text.oil) in that
order before the caller. Both functions return `result<bytes, FileTextError>`.

| Call | Effects | Input |
| --- | --- | --- |
| `files_read_text(base, name, work, start, capacity)` | `native, fs` | Same directory, filename and reservations as `files_read`. Only the bytes actually read are decoded. |
| `files_decode_text(start, size)` | `native` | An existing span of one byte per cell. Checks bounds and leaves every cell unchanged. |

The result is an immutable copy that survives reuse of all input cells.
The [UTF-8 validator](../utf8/#validation) checks the prefix before the
first NUL. A malformed sequence beginning in this prefix takes precedence,
even if NUL interrupted it. Valid input keeps every byte, including a BOM
or CRLF. Each successful conversion spends the byte length plus one
terminator from the shared arena, even for empty text. A failed conversion
allocates no text. Any path allocation still counts.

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

`FileTextError` preserves `InvalidPath`, `Workspace` and `NotRegular`
with the same payloads. Its remaining variants are listed below.

| `FileTextError` variant | Meaning |
| --- | --- |
| `Io(code)` | Original positive Linux errno, including 2 for missing and 27 for over capacity |
| `PathArenaFull(required)` | Bytes needed for the joined path and terminator |
| `InvalidUtf8(at)` | Zero-based byte offset of the first malformed sequence, relative to the file or span. A cell above 255 is malformed. |
| `Nul(at)` | Zero-based byte offset of the first NUL, which Oil `bytes` cannot represent |
| `TextArenaFull(required)` | Bytes needed for the validated content and terminator |

## Verification

Run `bootstrap/lib/files/verify.sh` from the repository root. The runner
builds for Linux x64 and ARM64 with `--strict-borrows --must-use` and
runs the host tests and example in a fresh directory. Set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to an absolute emulator path to run
both targets and compare images and source maps across seeds.

The [binary tests](tests.oil) cover all byte values, fold order, refusal
of traversal and links, exclusive creation, path limits and workspace
overlap. The [text tests](text_tests.oil) check first-error offsets,
the largest file, immutable copies, arena exhaustion and an untouched
stdin pipe. They repeat failed and successful reads 96 times with a
32-descriptor limit to catch leaks.
