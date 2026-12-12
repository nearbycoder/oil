# Freestanding opaste

Build from the repository root with a new output path.

```sh
bootstrap/tools/opaste/build.sh ./opaste linux-x64
printf 'a\nb\nc\n' | ./opaste - -
```

Use `linux-arm64` to target ARM64. The resulting Linux executable uses
only Oil and system calls. Run `bootstrap/tools/opaste/verify.sh` with
Python 3 and GNU paste to compare raw output and status. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to compare compiler
images and run the other architecture as well.

`opaste [--] [- ...]` reads LF-delimited records from stdin. With no
operands it prints each record alone. Each `-` consumes the next record
of the same stream in its column. TAB separates columns, including empty
fields at the end of the final row. An unterminated final record receives
an LF. Other bytes pass through unchanged. Input and output each use a
64 KiB buffer with no limit on record length. Only stdin is supported.
