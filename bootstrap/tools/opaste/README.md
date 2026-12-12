# Freestanding opaste

Join lines with a byte-oriented subset of GNU paste.

Build from the repository root with a new output path.

```sh
bootstrap/tools/opaste/build.sh ./opaste linux-x64
printf 'a\nb\nc\n' | ./opaste - -
./opaste names.txt values.txt
printf 'a\nb\nc\n' | ./opaste -s -d,
printf 'a\0b\0c\0' | ./opaste -z - -
```

Use `linux-arm64` to target ARM64. The resulting Linux executable uses
only Oil and system calls. Run `bootstrap/tools/opaste/verify.sh` with
Python 3 and GNU paste to compare raw output and status, check storage
boundaries and exercise I/O failures. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to compare compiler
images and run the other architecture as well.

`opaste [-sz] [-d LIST] [--] [FILE ...]` reads stdin with no operands.
Each `-` consumes the next record of the same stream.
Named files have independent cursors, including repeated paths. Use
`--` before names that start with a dash and `./-` for a file named `-`.

By default TAB separates corresponding fields until all inputs end.
Exhausted inputs contribute empty fields. Use `-s` or `--serial` to
join all records of each operand into one TAB-separated row. Empty
inputs then produce a blank row.

Records end in LF by default. Use `-z` or `--zero-terminated` for NUL
on both input and output. Each output row receives a terminator even
when the last input record was unterminated. Other bytes, including
embedded newlines under `-z`, pass through unchanged. Serial mode, a
single named file and repeated stdin operands stream through 64 KiB
buffers with no file or record length limit. Internal record terminators
are replaced in place. A skipped separator splits the output into spans.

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

Supply at most 4,096 operands. In parallel mode with multiple operands,
named files share 32,000,000 bytes of packed storage. Stdin still streams.
Use regular files for the named columns because they are read in full
before the first row. An open failure stops parallel processing and skips
only that operand in serial mode. Read errors end the affected file and
set a failing exit status. Success exits 0. Invalid options, I/O and
limit errors exit 1.
Use full long options. GNU abbreviations, version output and localized
diagnostics are outside this subset.
