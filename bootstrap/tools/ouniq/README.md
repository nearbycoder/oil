# ouniq

Filter adjacent equal lines on Linux x64 or ARM64. A group ends at the
first different line, so nonadjacent copies remain separate.

From the repository root, choose a new executable path and run

```sh
bootstrap/tools/ouniq/build.sh out/ouniq linux-x64
printf 'a\na\nb\na\n' | out/ouniq -cd
bootstrap/tools/ouniq/verify.sh
```

Use `linux-arm64` to cross-compile. Verification builds both ELF images
and compares output and status against GNU `uniq` with `LC_ALL=C` and
Python 3. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the
other target too. The executable itself uses only Oil and Linux syscalls.

## Usage

`ouniq [OPTION]... [--] [INPUT|- [NEW_OUTPUT|-]]`

By default, print the first line of each group. Missing file operands
and `-` use stdin or stdout. Use `--` before filenames starting with a
dash. Output file operands require a new pathname. Existing files and
symlinks are never replaced. Shell redirection can supply an open file.

* `-c`, `--count` prefix each selected line with the decimal group size
  right-aligned in at least seven columns, followed by a space. The
  counter saturates at 2⁶⁴ − 1.
* `-d`, `--repeated` select groups of two or more lines.
* `-D`, `--all-repeated[=METHOD]` print all original lines in repeated
  groups. The default `none` adds no separators. `prepend` inserts an
  empty record before every repeated group and `separate` inserts one
  between printed groups. With `-z`, that empty record is a NUL byte.
  Combining `-D` with `-u` omits the final line of each repeated group,
  as in GNU uniq. Combining `-D` with `-c` is an error.
* `-u`, `--unique` select singleton groups. Combining `-du` selects none.
* `--group[=METHOD]` print all records, including singletons, with an
  empty record between groups. The default `separate` adds nothing at
  the edges. `prepend` adds a leading separator, `append` a trailing
  one and `both` adds both. Empty input always produces empty output.
  This option conflicts with `-c`, `-d`, `-D` and `-u`.
* `-i`, `--ignore-case` compare ASCII letters without regard to case.
  Bytes above 127 are unchanged. Locale-specific folding is unsupported.
* `-z`, `--zero-terminated` read and write NUL-delimited records.
  With `-f`, embedded newlines also separate fields, as in GNU uniq 9.12.
* `-f N`, `--skip-fields=N` skip N fields. Each consists of any leading
  spaces and tabs followed by a run of bytes other than space and tab.
* `-s N`, `--skip-chars=N` skip N bytes after any skipped fields.
* The historical forms `-N` and `+N` skip N fields and N bytes,
  respectively. Digits in short option clusters accumulate until an
  explicit `-f` or `--skip-fields` resets them. For example, `-1c2`
  acts like `-c -f12`. Use `--` before numeric filenames such as `+3`.
* `-w N`, `--check-chars=N` compare at most N bytes after both skips.
  With `-w0`, all lines have the same empty comparison key.
* `--help` prints a summary.

The comparison options leave output bytes intact. For example, `-cf1 -w3`
merges `a abc` and `b abd` since both keys begin with a space and `ab`.
Numeric arguments are nonnegative decimal integers. When combining
short options, put `-f`, `-s` or `-w` last in the cluster.

## Limits

Each record can contain up to 15 MiB before its delimiter. The total
input and group lengths can exceed the workspace. The scanner reads
up to 64 KiB at a time, locates delimiters with 64-byte masks, and
retains one pending record and an unfinished record across reads.
It preserves carriage returns and other raw
bytes, and adds a missing LF (or NUL with `-z`) to a final nonempty record.
Output is buffered. Invalid arguments, input and write errors, and
oversized lines exit 1. Exclusive output creation errors exit 2 in the
Oil runtime. Errors can leave a partial output. Only the listed options
are implemented.
