# Freestanding otail

Build from the repository root using a new output path. The script picks
the checked-in Oil seed for the Linux host. Use `linux-arm64` as the second
argument to produce an ARM64 executable.

```sh
bootstrap/tools/otail/build.sh /tmp/otail linux-x64
printf 'abcdef' | /tmp/otail -c 3
bootstrap/tools/otail/verify.sh
```

The executable uses Oil and Linux system calls only. Byte mode reads
binary stdin directly into a circular buffer and writes the last requested
bytes in at most two spans. The retained suffix must fit in 16 MiB. A
larger request works when the actual input fits. An oversized result
produces a diagnostic and status 1.

Verification needs Bash, Python 3 and GNU coreutils. It validates the seeds
and both ELF images and compares native output and status with GNU tail.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run both targets
and compare both seeds' builds. All test artifacts are temporary.

The default is the last ten lines. Use `-n 1000` or `-n1000` to change
the count, `-z` for NUL-delimited records, or `-c 65536` for raw bytes.
An unterminated final record counts as one. A trailing delimiter belongs
to the record it closes. Record mode reserves one extra byte to verify
that the first selected record fits at the 16 MiB boundary.

A leading plus starts at the given one-based position, for example
`-n +2`, `-zn+3` or `-c+65537`. Positions +0 and +1 both select all input.
This mode skips the prefix and streams the rest through a 64 KiB buffer
without a result size limit. A plain zero suffix exits without reading.

Supply up to 4096 files in command-line order. With no file, or for each
`-`, the command reads stdin at its current position. Use `--` before names
that begin with a dash. The command shows headers for multiple operands,
`-q` suppresses them and `-v` forces them. Headers use GNU coreutils 9.12
shell-style quoting, including `'standard input'`. The C locale escapes
non-ASCII bytes. Other locales assume printable non-ASCII filenames.

An open failure sets status 1 and processing continues with later files.
Diagnostics use otail's own wording. A read error in byte mode or while
streaming after a prefix skip stops processing, as does a write error.
