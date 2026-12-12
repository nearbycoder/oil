# Freestanding owc

Build with a checked-in Linux seed from the repository root. The output path
must be new. Choose either target on a Linux x64 or ARM64 host.

```sh
bootstrap/tools/owc/build.sh ./owc linux-x64
printf 'a\nb\n' | ./owc -lc
bootstrap/tools/owc/verify.sh
```

The executable contains only Oil code and the seed's Linux syscall runtime.
It counts newlines with `packed_count` and uses the length of each successful
read for byte and C-locale character counts. Input streams use a 128 KiB
buffer. For multi-column output it uses `/proc/self/fd/0` to distinguish
regular files from pipes, falling back to seven columns without procfs.

Verification needs Bash, Python 3 and GNU wc. It validates both ELF images
and compares stdout bytes, exit status and presence of diagnostics. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run both targets and
compare the two seeds' builds byte for byte.

With no switches, owc prints newline, word and byte counts. Use -l, -w, -m
and -c individually or together. Word separators are space and bytes 9 through 13.
As with GNU coreutils 9.12 in the C locale, byte 160 also separates words
unless `POSIXLY_CORRECT` is set. The word counter uses 64-byte masks and carries the
previous separator bit between reads, even when a word exceeds the buffer.
NUL is an ordinary nonspace byte.

`-L` or `--max-line-length` measures printable ASCII columns. Tabs advance
to the next multiple of eight, including when already at a tab stop. LF,
CR and form feed reset the column. Only LF increments the line count.
The final unterminated line contributes to the maximum.

## Files and totals

```sh
./owc -lw README.md bootstrap/README.md
printf 'two words' | ./owc -Lwc README.md - -
./owc -c -- -filename
```

A literal `-` uses the original stdin at its current position. Named files
are opened independently, with stdin restored after each. The default total
appears for multiple operands, even if one fails. Counts add and display
widths take the maximum. Column width depends on the sum of regular file
sizes. Nonregular inputs set a minimum of seven except for one count on
one input. A missing file produces a diagnostic, a nonzero status and no
row. A read error also sets failure status and prints counts so far.

Byte and character counts alone can use the size of a freshly opened
regular file via procfs, including sparse files. Zero sizes, small page
multiples (up to 64 KiB), streams and inherited stdin use reads instead.
Use stable files. Virtual files that report other inaccurate positive sizes
can give inaccurate byte counts. I/O errors use owc diagnostics. The
command uses unsigned 64-bit counters and assumes counts fit.

Use `--total=always` to include a total even for one input or
`--total=never` to omit it. The default is `--total=auto`.
`--total=only` prints just the aggregate numbers without padding or a
label. Unambiguous long option and total mode prefixes work. Options may
follow filenames except when `POSIXLY_CORRECT` is set. Filenames containing
LF use GNU-style shell quoting. Other names print literally.

`--help`, `--version` and `--debug` describe this implementation. Diagnostic
wording differs from GNU wc.
