# Oil development log

The 1,000-iteration campaign starts after [0a98478](https://github.com/nearbycoder/oil/commit/0a98478091296be046f735636c05e8ce297cbc53).
Use a commit with a tested implementation, distinct compatibility contract or
reproducible measurement as the unit of progress. A suite with 1,000 generated
inputs is one investigation. Repeated test runs, deployment commits and
unmodified third-party results contribute no iterations.

## First 100 changes

The [first 100 commits](https://github.com/nearbycoder/oil/compare/0a98478...242dd8b)
include file and stream I/O, indexed diagnostics, component libraries, new
target generators and hosted command repairs. The history records scoped
experiments and their associated code. The [roadmap](roadmap.md) tracks
the older feature backlog separately.

* [Hosted compatibility](../bench/results/conformance.json) now covers 735
  cases after 430 new native contracts. Each comparison checks stdout and
  exit status, with sorting on selected listings. The full matrix passed on
  the Linux x64 build at ef2a8d1. These results apply only to the hosted CLIs.
* All five [freestanding commands](../bootstrap/tools/README.md) run from
  the self-hosted compiler. Use the [separate harness](../bench/freestanding.py)
  to verify their outputs before measuring. None led Blood on median wall
  time in the [first complete run](../bench/results/history/freestanding-first.json)
  at [5982d60](https://github.com/nearbycoder/oil/tree/5982d60). This run used
  31 shuffled rounds on logical CPU 6. Search and JSON have the largest
  gaps. Keep this measurement available as the baseline for compiler work.
* New independent generators cover [integer Wasm](../bootstrap/targets/wasm/README.md),
  [Windows x64](../bootstrap/targets/windows/README.md) and
  [macOS ARM64](../bootstrap/targets/macos/README.md). Each implements a subset.
  Windows tests ran under Wine. Apple signing and execution need an Apple host.
* Compiler verification includes self-compilation, cross-generation, an
  independent reference build, and actual execution on Linux x64 and emulated
  Linux ARM64. Use [the test script](../scripts/verify.sh) with
  `QEMU_AARCH64` set to include emulated execution.

## Following changes

Shorter machine instructions and inlining remove call overhead from cell
access and arithmetic. A separate 64 MiB zero-fill region enables packed
pixels only when a program accesses them. Future runs should compare
identical inputs, flags and reference binaries and retain slow cases.
