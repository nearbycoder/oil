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
