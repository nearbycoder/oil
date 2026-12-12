# Freestanding otr

Translate bytes from stdin to stdout. The executable uses Oil and Linux system
calls, with no runtime dependency on an installed `tr`.

From the repository root, choose a new output path and run

```sh
bootstrap/tools/otr/build.sh out/otr linux-x64
printf 'a cab\n' | out/otr abc ABC
bootstrap/tools/otr/verify.sh
```

Both Linux x64 and Linux ARM64 are supported. Omit the target for the host.
Verification builds both images, checks their ELF headers and compares the
native executable with GNU `tr` under `LC_ALL=C` using Python 3. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to test both targets.

## Usage

`otr [-t] [--] STRING1 STRING2` maps bytes at corresponding positions.
The last mapping for a repeated byte wins. A short target repeats its last
byte unless `-t` or `--truncate-set1` truncates the source. Extra target
bytes have no effect. Use `--` before a source beginning with a dash.

This subset currently accepts literal byte strings. Each operand can occupy
up to 131072 bytes subject to the operating system's argument limit.
Input can contain any bytes, including zero, and has no total size limit.
The program processes up to 128 KiB per read. It exits 0 on success or 1
for usage errors and reported I/O failures. Diagnostic text differs from GNU.
