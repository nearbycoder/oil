# Freestanding opaste

Build from the repository root with a new output path.

```sh
bootstrap/tools/opaste/build.sh ./opaste linux-x64
printf 'a\nb\nc\n' | ./opaste - -
./opaste names.txt values.txt
```

Use `linux-arm64` to target ARM64. The resulting Linux executable uses
only Oil and system calls. Run `bootstrap/tools/opaste/verify.sh` with
Python 3 and GNU paste to compare raw output and status. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to compare compiler
images and run the other architecture as well.

`opaste [--] [FILE ...]` reads LF-delimited records. With no operands
it prints each stdin record alone. Each `-` consumes the next record
of the same stream. Named files have independent cursors, including
repeated paths. Use `--` before names that start with a dash.

TAB separates corresponding fields until all inputs end. Exhausted
inputs contribute empty fields. An unterminated final record receives
an LF. Other bytes pass through unchanged. Stdin and stdout each use
a 64 KiB buffer with no limit on stdin record length.

Supply at most 4,096 operands. Named inputs are intended for regular files
and share 4,000,000 bytes of storage. A named input error stops processing
before the first row. Invalid options, I/O and limit errors exit 1.
