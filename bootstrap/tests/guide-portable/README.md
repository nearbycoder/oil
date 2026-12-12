# First programs across native compilers

Run this offline smoke test from the repository root with Python 3.9+.

```sh
python3 -IB bootstrap/tests/guide-portable/verify.py
```

The test reads the first program and the Unix and PowerShell compiler
arguments from [AGENTS.md](../../../AGENTS.md). It checks the arguments
against the [driver profiles](../../agent/profile/language.json) and
confirms the [install demo](../../../scripts/installs.mjs) supplies the
same Oil source for PowerShell. It passes argument arrays directly to
local compilers, substituting fresh temporary paths. No document commands
run in a shell.

The guide program prints `42`. The first Oil block in the
[README](../../../README.md) prints `128`, and changing the request count
to zero should print `0`. Each successful JSON check must predict the built
image size. Removing the guard must give exit 2 and a division-by-zero
diagnostic at the slash. The test stops before building that input.
It also checks the guide's [lookup example](../result-options/lookup.oil)
with the same arguments. On execution its seven output lines must match
the [expected trace](../result-options/lookup.out), including a missing
value, an empty string and an error with the largest unsigned index.

* Linux x64 and ARM64 run the host seed and its outputs. Set
  `QEMU_AARCH64` or `QEMU_X86_64` to the other CPU's emulator if it is
  outside `PATH`.
* On Linux, the [PE generator](../../targets/windows/) checks and builds
  the programs. The Windows verifier inspects the x64 images without
  executing them.
* With Linux ARM64 or `qemu-aarch64`, the [Darwin adapter](../../targets/macos/verify_shared.py)
  runs the Apple silicon seed and its outputs on Linux. Otherwise the
  cross-compiler builds Mach-O images for layout and signature checks.
  On Apple silicon macOS the test runs just the native seed and its outputs.
