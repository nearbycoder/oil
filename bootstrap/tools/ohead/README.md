# ohead

Build a standalone Linux executable from the repository root. Choose a
new output path. The build script uses the checked-in Oil seed matching
the build host and accepts `linux-x64` or `linux-arm64` as the target.

```sh
tmp=$(mktemp -d)
bootstrap/tools/ohead/build.sh "$tmp/ohead" linux-x64
printf 'a\nb\nc\n' | "$tmp/ohead" -n2
"$tmp/ohead" -c 1048576 < input.bin
bootstrap/tools/ohead/verify.sh
```

The Oil executable uses Linux system calls directly. By default it prints
ten lines. Positive `-n` (line) and `-c` (byte) counts stream through a
128 KiB packed buffer with no input or line length limit. A count of zero
returns without reading. Unterminated lines and embedded NULs are preserved.

Verification uses Python 3 and GNU head, with temporary builds for both
architectures. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run
the same checks for the other architecture.

`-z` or `--zero-terminated` selects NUL-delimited records. `-q` suppresses
headers and `-v` forces them. Short flags can be combined, for example
`-vzn2`. The last count and the last header flag win. Long options accept
unambiguous abbreviations, separate counts and attached counts with `=`.
Use `--help` for a summary.

File operands are processed in order. Use `-` for stdin and `--` before
option-like paths. Multiple files get headers in the style of GNU
coreutils 9.12, including shell quoting and a blank line between headers.
Opening or reading a bad input reports an error and sets exit status 1
while remaining inputs still run. Diagnostic wording is specific to ohead.

A line read may consume extra bytes from stdin. On repeated `-` operands,
ohead uses Linux `/proc/self/fd/0` metadata to recognize regular files and
retains unread bytes for the next operand. Oil has no seek primitive to
restore the offset seen by a parent process. Pipes and unavailable procfs
use ordinary block read-ahead. Byte limits never read beyond the count.

`-c -N` (also `-c-N` or `--bytes=-N`) prints all but the final N bytes.
The packed ring holds at most 16 MiB of pending suffix plus one read
block. The stream itself can be arbitrarily long. A larger negative
count still works on inputs up to 16 MiB. If the pending suffix exceeds
that limit, ohead diagnoses the input and returns status 1. Negative zero
prints all bytes.

`-n -N` omits the final N records, including a nonempty unterminated
record. The same 16 MiB bound applies to the **combined pending suffix**
after each read. A single long record can exceed it. Output already
streamed remains visible on error and later files still run. This limit
also applies with `-z`. Negative zero copies the entire input.
