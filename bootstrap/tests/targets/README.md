# Freestanding target tests

Run from the repository root on Linux x64 or ARM64.

```sh
bootstrap/tests/targets/verify.sh
```

The test host needs Bash, Python 3.6+ with its standard library, coreutils
(including `sha256sum`), `cmp`, and Bubblewrap with permission to run
`bwrap --unshare-all`. The temporary filesystem must allow execution.
All dependencies are for testing only. The suite works offline.

The runner verifies checksums and parses both seeds before executing either.
It then rebuilds the native compiler twice and uses the second generation
to reproduce the other seed. Each build has a fresh isolated root containing
only the read-only compiler, read-only `oil.oil` and an empty writable output
directory. Isolation failures fail the test.

The native seed always compiles [scalar.oil](scalar.oil) and
[bytes.oil](bytes.oil) for both targets. To run the full matrix on x64,
provide a QEMU user-mode executable.

```sh
QEMU_ARM64=/usr/bin/qemu-aarch64 bootstrap/tests/targets/verify.sh
```

`QEMU_AARCH64` is also accepted for compatibility with the main bootstrap
suite. On ARM64, set `QEMU_X64` to `qemu-x86_64`. With an emulator, both
seeds build both programs for both targets. For each target the binaries
must match byte for byte. Every runnable image must exit successfully with
empty stderr and exact expected stdout, including the trailing NUL in the
binary test. Without an emulator the runner explicitly skips guest execution
and comparisons between compilers.

## Offline checks alone

These commands need only Python. They never execute the images. The checker
enforces Oil's specific ELF64 layout, including fixed load addresses, RX and RW
permissions, non-overlapping ranges and a file-backed entry after the headers.
The negative tests modify in-memory copies. A structural check cannot establish
the provenance or behavior of the machine code.

```sh
python3 bootstrap/tests/targets/check_elf.py linux-x64 bootstrap/seeds/oil-linux-x64
python3 bootstrap/tests/targets/check_elf.py linux-arm64 bootstrap/seeds/oil-linux-arm64
python3 -B bootstrap/tests/targets/test_elf.py
```
