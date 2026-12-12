# Freestanding opaste

Build from the repository root with a new output path.

```sh
bootstrap/tools/opaste/build.sh ./opaste linux-x64
printf 'a\nb\nc\n' | ./opaste - -
./opaste names.txt values.txt
printf 'a\nb\nc\n' | ./opaste -s -d,
```

Use `linux-arm64` to target ARM64. The resulting Linux executable uses
only Oil and system calls. Run `bootstrap/tools/opaste/verify.sh` with
Python 3 and GNU paste to compare raw output and status. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to compare compiler
images and run the other architecture as well.

`opaste [-s] [-d LIST] [--] [FILE ...]` reads LF-delimited records. With no operands
it reads stdin. Each `-` consumes the next record
of the same stream. Named files have independent cursors, including
repeated paths. Use `--` before names that start with a dash.

By default TAB separates corresponding fields until all inputs end.
Exhausted inputs contribute empty fields. Use `-s` or `--serial` to
join all records of each operand into one TAB-separated row. Empty
inputs then produce a blank row. An unterminated final record receives
an LF. Other bytes pass through unchanged. Stdin and stdout each use
a 64 KiB buffer with no limit on stdin record length.

Use `-d LIST`, `-dLIST` or `--delimiters=LIST` to replace TAB. Each gap
consumes one byte of the list, even between empty fields. The list wraps
at its end and starts over for each output row. An empty list joins
fields without a separator. The last list wins. Group short flags as
in `-sd,:`. The list may contain up to 8,192 bytes before escape expansion.

In the list, `\0` skips the current separator and still advances the
cycle. Use `\b`, `\t`, `\n`, `\v`, `\f` and `\r` for ASCII control bytes.
A backslash quotes any other following byte, so `\\` is one backslash.
A lone trailing backslash is invalid. For example, the following prints
`ab,cd` on one line.

```sh
printf 'a\nb\nc\nd\n' | ./opaste -sd '\0,'
```

Supply at most 4,096 operands. Named inputs are intended for regular files
and share 4,000,000 bytes of storage. In serial mode that limit applies
per file. A named input error stops parallel processing before the first
row. Serial processing skips unreadable files and continues with later
operands. Invalid options, I/O and limit errors exit 1.
