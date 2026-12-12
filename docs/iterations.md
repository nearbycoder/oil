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

## First thousand commits

The [campaign history](https://github.com/nearbycoder/oil/compare/0a98478...70e9eb7)
contains 1,050 commits through `70e9eb7`, including examples, tests,
measurements and documentation. Excluding commits that touch only Markdown
or text files leaves 1,027 changes. Under that filter the thousandth change
was [a range-loop optimization](https://github.com/nearbycoder/oil/commit/69a75bf).
These counts describe development activity. The [three-run comparison](../bench/README.md#self-hosted-tools-on-linux-x64)
and [compatibility reports](../bootstrap/tools/) measure results.

The following checkpoints use the complete commit sequence, including docs.
Each row names the change at that point. To inspect the intervening changes,
run `git log --reverse --oneline 0a98478..cb094fa`.

| Commit number | Revision | Change |
|---:|---|---|
| 100 | `242dd8b` | Project input records directly and batch output |
| 200 | `531a5fe` | Stream CSV with mixed line endings |
| 300 | `23e7df4` | Normalize timestamps and preserve time zone offsets |
| 400 | `5648443` | Count binary input and report frequent values |
| 500 | `af209f9` | Sort and deduplicate arrays with stable merge passes |
| 600 | `07fe329` | Emit decimal and UTF-8 output from Wasm |
| 700 | `1688fcd` | Support lexical filters, recursion and path streams |
| 800 | `5affe49` | Compare compatibility reports across targets |
| 900 | `98fff6c` | Test jq stream round trips and invalid events |
| 1,000 | `cb094fa` | Check signed image sizes in the Darwin generator |
