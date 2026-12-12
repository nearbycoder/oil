# ocut

Select bytes from standard input with a freestanding Linux executable.
From the repository root, choose a new output path and run

```sh
bootstrap/tools/ocut/build.sh out/ocut linux-x64
printf '2026-02-11 sale\n' | out/ocut -b 1-10
bootstrap/tools/ocut/verify.sh
```

Use `linux-arm64` to cross-compile. Verification builds both targets,
checks the ELF files and compares the native output and status with
GNU cut. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run
comparisons for the other target too.

`-b N`, `-b N-M`, `-b -M` and `-b N-` accept one-based inclusive
positions through 18446744073709551614. The value can be attached.
Input is binary, with LF ending each record. A final nonempty record
without LF receives one. Empty input produces no records.

The input may span any number of reads. Records are limited to 16 MiB
excluding the terminator. Larger records and invalid options fail with
status 1. Output from earlier reads may already have been written.

## Lists and complements

`-b` and `--bytes` take a list of up to 65,536 ranges. Separate them
with a comma, space or tab. Overlaps and duplicates emit each byte once
in input order. `--complement` selects the gaps in that union.
For example, `ocut --complement -b2-4,8-` keeps bytes 1 and 5 through 7.
The list is sorted once in O(n log n) time. Space usage depends on the
number of ranges, independently of their largest position.
