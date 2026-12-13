# Installation dependencies at v0.2.0

[DIST-1](../../../docs/oil-0.3.md#5-make-the-toolchain-installable-as-a-unit)
uses the [experimental release](../../../docs/releases/v0.2.0.md) at
`7f8c078f3cdfca4fc3184e1ba5fbecab2998840d`. The
[recorded evidence](v0.2.0.json) separates acquisition, checkout scripts,
installed executables and the verifier. The four downloads each contain
**one compiler**. With a source file and a fresh writable output path, each
compiler checked and built the manifest example offline. Every program
printed `42`. On all four, `oil test .` exited 2 with usage on stderr.

## Installed binaries

The table covers direct OS dependencies of the checked compiler, programs
and tools. Every exercised Oil command runs as a single program. It needs
no external linker, SDK, compiler runtime, package manager or shell.
Running a sequence, supplying input streams and launching an output image
remain the caller's responsibility.

| Host | Direct requirements | Evidence collected on Linux x64 |
| --- | --- | --- |
| Linux x64 | Kernel ELF loader and system calls. No interpreter or dynamic libraries. | Native commands and a separate QEMU x86-64 replay with matching reports and images. |
| Linux ARM64 | Same ELF contract, with ARM64 system calls. | Release seed and outputs under QEMU AArch64. Tool images cross-built from Linux x64. |
| Apple silicon | Mach-O, `/usr/lib/dyld`, `/usr/lib/libSystem.B.dylib` for startup, Darwin system calls. No imported functions. | Cross-rebuilt seed matched. Checked load commands and ad hoc signatures. Ran adapted instructions under QEMU AArch64 with Linux I/O. No Darwin loader or hardware run. |
| Windows x64 | PE32+ console loader, `KERNEL32.dll` and `SHELL32.dll` for the compiler. Hello and the counter import only `KERNEL32.dll`. | Rebuilt the release PE from the six tagged sources. Inspected imports and ran the PE compiler and outputs under Wine. No Windows hardware run. |

Use the manifest argument arrays `check --json hello.oil` then
`build hello.oil -o ./hello` (output `hello.exe` on Windows). Stop on a
failed check. The [counter](../../examples/project/) also works as three
ordered sources on all four hosts and prints `Remaining stock: 12`.
The verifier adds `--must-use --strict-borrows` for the Unix counter and
generated tests. Windows uses ordinary check and build. Linux also
generated a source map and replayed four saved model events. The Mac seed
treated `--map` as a missing input and exited 2. A separate
[map-enabled compiler](../../targets/macos/#optional-source-maps) is needed
to produce Mac maps.

Linux execution needs standard descriptors, argument and memory space,
readable inputs and exclusive file creation. The traces include
`statx` for metadata, `dup2` or `dup3` for redirection and memory mapping
in cycle analysis. The startup `madvise` is an optional hint. Mac file
inspection uses Darwin `fstatat64`. Windows uses Win32 file handles and
wide command lines. See each PE image's `imports` for the exact symbols.
System libraries' internal dependencies vary by OS build.

### Tools installed separately from a checkout

[Oilbox](../../tools/oilbox/) supplies the following programs on Linux
and Apple silicon. The probes used copies of the executables and fixture
inputs, without installation receipts, a compiler on PATH or other source
trees in the working directory.

| Commands exercised | Inputs or extra facilities |
| --- | --- |
| `opack lock`, `graph-locked`, `snapshot-locked` | A local `Oil.pack` and its vendored sources. Locked commands require `Oil.lock`. No registry or cache. |
| `ofmt` and `ofmt --check` | Source on stdin. The caller saves the output. |
| `odoc --all --search`, `odoc --diff --all` | Ordered source paths. The API stayed compatible after formatting. |
| `oindex --name`, `olint --json` | Ordered source paths. |
| `oaddr --image … --functions` | Matching image and map. The Mac reader consumed the Linux x64 pair. |
| `ocycle snapshot` and `context` (Linux) | Matching sources, snapshot digest and `check --json --detail` cycle diagnostic on stdin. |
| `olsp` (Linux) | Framed LSP messages on stdio. Tested initialize. Optional diagnostics need a separate checker and private Unix stream socket. |

Windows has no Oilbox recipe. With the same ordered Oil sources, the PE
compiler built `oindex.exe` and `olint.exe` and both ran under Wine.
The first errors in `opack`, `odoc` and the test helper point to `export fn`
in the ASCII, UTF-8 and JSON libraries. The formatter and address reader
fail at declarations needing `stderr`. Each returned 2. See the Windows
`*Check` entries for the full argument vectors, codes and spans.

## What a locked project still needs

A direct compiler check succeeded after a one-byte change to the vendor
file. In the same directory `opack snapshot-locked .` exited 2, emitted
no snapshot and named `vendor/stock/order.oil`. It also rejected an
existing but unlisted sibling import. The stale-lock diagnostic gives a
path without a package name or digest.

The tagged [oproject](../../tools/oproject/) script performs orchestration.
Oilbox omits the compiler, project driver and test helper. Using the extra
[helper](../../tools/oproject/suite.oil), the verifier ran `prepare`,
substituted the generated entry in a temporary copy, checked and built
the runner, saved its output, then supplied the saved rows to `results`.
All three test identities passed on both Linux CPUs and the Mac adapter.
Python performed these steps in the probes. The original Bash driver
ran independently on Linux x64.

A native driver needs to preserve the validated ordered snapshot through
compilation, keep file boundaries, and report package and digest before
compilation on a lock mismatch. It needs in-process entry points or a way
to launch Oil programs with explicit arguments, pass streams, wait and
collect exit status. The tagged compiler has no child process primitive.
Format and documentation also need explicit invocation. This baseline
does not claim DIST-2 or a complete offline bundle.

### Processes outside the installed binaries

* The [download instructions](../../../scripts/installs.mjs) use a Unix
  shell, `mkdir`, `curl`, `chmod` and `sha256sum` on Linux or
  `shasum -a 256` on macOS (Perl and Digest::SHA). Windows uses
  PowerShell with `New-Item`, `Invoke-WebRequest`, `Get-FileHash` and
  `Set-Content`. Acquisition needs HTTPS and trusted certificates. The
  verifier generated the panel locally without downloading anything.
* `oilbox list/install/manifest` use `/usr/bin/env python3`, Python 3.8+
  and its standard library including `fcntl`. Install and manifest need
  the checkout, checksums, matching seed, recipe inputs, and a private
  prefix with directory locks and atomic rename. A cold install runs
  the seed. The `opack`, `oaddr`, `ocycle` and `olsp` recipes also use
  `/usr/bin/env bash`, `uname` and `dirname`. The LSP build adds
  `mktemp`, `rm` and a generated Oil adapter.
* Unix `oproject` uses `/usr/bin/env bash`, `uname`, `mktemp`, `rm`,
  the checkout seed and the `opack` recipe. It needs executable scratch
  storage. Check/build/test unpack with `mkdir`. Safety flags copy the
  seed with `cp`. Application tests add the suite helper, `mv` and the
  generated runner. A deadline adds `mkfifo` and a Bash timer. Builds
  use `wc`, `link` on a hard-link-capable destination and the host
  SHA-256 utility above. Caching can add `stat`, `cat`, `cp`, `mv`,
  `tail` and `chmod`. Messages use `sed` and help uses `cat`.
  The Linux measurements include cold and warm builds. macOS uses BSD
  `stat` and `shasum` by script inspection.
* The optional [checked LSP launcher](../../tools/olsp/checked.sh)
  needs Bash with `coproc`, `mktemp`, `rm`, writable `/tmp` and both
  executables. Building the checker adds `cat`, compiler sources and
  generated Oil helpers to the LSP build requirements.
* The separate [Wasm generator](../../targets/wasm/) needs a checkout
  build. Both hello modules ran in Node with the sole import
  `oil.emit_byte`. A Wasm engine and the imports of the actual module
  are required. No browser was exercised. The Rust reference profile,
  experimental Intel Mac and unrelated checkout tools are outside the
  four release downloads.

## Reproduce offline

Run from a Linux x64 checkout with the annotated tag and its local objects.
The verifier reads the tag through Git, verifies its revision, extracts a
private archive and checks the three seeds against the tagged release
table **before** running the staging script. It regenerates the manifest
and checks all four file lengths and SHA-256 digests before the demos.
Changes to newer seeds and scripts cannot update this baseline.

```sh
python3 -IB bootstrap/tests/install-deps/verify.py
python3 -IB bootstrap/tests/install-deps/verify.py --full
```

Verification uses Python 3.12+, Git, Node, `llvm-readobj`, the Linux
checkout commands above, `/bin/sh`, `realpath` and a writable executable
temporary filesystem. Put `qemu-x86_64`, `qemu-aarch64` and `wine` on
PATH or set `QEMU_X86_64`, `QEMU_AARCH64` and `WINE` to executable paths.
The QEMU runners need `-strace -D` support. Wine uses a fresh temporary
home and prefix with desktop integration disabled. The default run reports
missing runners and compares the available checks, including cross-built
images. `--full` requires all three. Use `--record NEW.json` to write a
fresh full report for review. It refuses to overwrite an existing path.

`checkout.pathCommands` lists names observed through a restricted PATH
on Linux x64. Oilbox resets PATH, so the verifier also replays the script
recipes through that directory and compares their bytes with the installed
tools. Missing Python or Bash gives status 127. Removing `mktemp` gives
a bootstrap failure and removing a recipe input breaks manifest lookup.
`targets.*.commands` records guest arguments and status, including
expected failures. `guestSyscalls` is the union of QEMU observations per
program. Traced opens and metadata reads must stay relative without
parent-directory components. The Mac rows show translated Linux calls.
PE evidence comes from import tables and Wine execution. An empty
search path alone cannot exclude absolute commands or network access.
These checks cover the listed invocations and make no general sandbox
guarantee.
