# Reproduce an offline Oil installation

Run [DIST-3](../../../docs/oil-0.3.md#5-make-the-toolchain-installable-as-a-unit)
from the root of a trusted Linux x64 checkout. Supply the **local** directory
printed by [Pages staging](../../../scripts/pages.sh) for this Git revision.
The verifier reads files directly. It never fetches the manifest URLs.

```sh
python3 -IB bootstrap/tests/install-03/verify.py "$pages" --full
```

Use `--record "$out/install.json"` to keep a receipt at a new path. This
implies `--full`. The receipt includes the revision, manifest and download
digests, verification tools, host methods, per-edit lock digests, arguments,
exit statuses, diagnostics, tests, imports and image hashes. The verifier
compares the actual bytes of both installs before saving the report.
Without either option it prints explicit skips for unavailable runners.

For an offline replay without building the rest of the site, stage just
the same downloads and manifests in a fresh directory. The following
uses Bash, Git, Node and the checkout build tools.

```bash
set -eu
out=$(mktemp -d)
pages="$out/pages"
mkdir "$pages"
scripts/native-downloads.sh "$pages"
git rev-parse HEAD > "$pages/version.txt"
node --input-type=module -e '
  import {installation} from "./scripts/installs.mjs";
  installation(process.argv[1], process.argv[2]);
' "$pages" "$(cat "$pages/version.txt")"
python3 -IB bootstrap/tests/install-03/verify.py "$pages" --record "$out/receipt.json"
```

## What the replay checks

* Check the version in Cargo, the revision in Git and `version.txt`, both
  manifest schemas, the four compiler and three driver targets, filenames,
  sizes, SHA-256 values, checksum list and demo arguments. Restage all seven
  files independently and compare them before executing any download.
  Staging checks and copies three seeds and builds the PE compiler and
  all three drivers. This assumes trusted local sources and seeds.
* Install each tool alone, twice, with separate working directories, homes
  and empty executable search paths. Use the manifest's argument arrays for
  the example that prints `42`. Require successful checks and predicted
  image sizes before running the outputs.
* Run the [stop readings project](../../examples/readings/) with the four
  native compilers and locked project commands. Execute both project tests
  and compare the images. Both Wasm modes must print the same three lines
  in Node and Chromium.
* Compile the [quarter turn](../signed-native/coordinates.oil) through
  each direct compiler and locked project driver. Require matching images
  for each target and the coordinates −7 and −12 on every path,
  including standalone and runtime Wasm.
* Generate the [Mac starter](../../../docs/mac-apps.md) with both
  `--crude` and `--menu-bar`. Check the installed driver's API manifest,
  both locks and the ARM64 object with its event symbol. Compare that
  project's unmodified countdown core across the Linux, Mac and Windows
  compilers and project drivers. Run the three tests on every native
  driver. Both Wasm modes must also print `1498` in Node and Chromium.
  [Native AppKit verification](../../tools/omac/#verify) separately
  exercises the GUI and SDK commands on Apple silicon.
* Have the Linux driver create CLI, API and Crude desktop projects.
  Check their locks independently, build and run all six project tests
  under `--checked`, execute the CLI and verify the rendered desktop
  preview. The HTTP server is built here. The [driver verifier](../../tools/odriver/)
  exercises it over loopback and tests `dev`. On Apple silicon create
  `cli` and `peek` with [omac](../../tools/omac/), verify dependency order
  in the lock and run both examples and all four tests under `--checked` through
  the adapter.
* Copy just the [stock counter](../../examples/project/)'s manifest, lock
  and three ordered sources. Recompute each lock independently. Require
  `odriver lock .`, `omac lock .` or `oil.exe project lock .` to agree
  before accepting an edit.
  All three tests pass initially and the program prints `Remaining stock: 12`.
* Change the call in `src/main.oil` to `reserve(20, 8)`. The vendor has
  no such function. After relocking, require the unknown function at line 4,
  byte column 24. A driver build and test must fail without creating outputs.
  Add a vendor implementation that forgets to reserve the extra item.
  Every locked driver mode must reject the stale vendor input and name
  package `stock` and its source. Current lock diagnostics omit the digest.
  The receipt preserves the old and new locks for comparison.
* Change the test to expect 11 and require only `test_remaining` to fail.
  Pass `wrap_add(requested, 1)` to `order` in the vendor implementation,
  relock and require all tests to pass and the counter to print 11.
  Compare each native project image to its direct build, reject a present
  but undeclared import and check Linux formatting and documentation.

## Coverage and dependencies

The [dependency ledger](dependencies.json) separates installed tools,
Wasm hosts and verification software. It covers direct dependencies for
this replay. The [0.2 audit](../install-deps/) covers earlier checkout
tools and online acquisition separately.

| Target | Execution in a full run | Scope |
| --- | --- | --- |
| Linux x64 | Native ELF | Compiler and standalone [odriver](../../tools/odriver/). Both emitted and in-memory test suites run. Direct launch uses `memfd_create` and `execveat`. |
| Linux ARM64 | QEMU user mode | Same downloads for ARM64. Run `odriver test . -o NEW` and execute that ELF with QEMU. No in-memory launch claim. |
| Apple silicon | [Darwin adapter](../../targets/macos/verify_shared.py) under QEMU | Verify Mach-O layout, load commands and ad hoc signatures for both the compiler and omac, then execute ARM64 instructions with Linux I/O. The [hardware suite](../../tools/omac/#verify) tests Darwin startup separately. |
| Windows x64 | Wine with a fresh private prefix per install | Inspect PE import tables. Use the [console compiler and its project commands](../../targets/windows/README.md#locked-projects) with Win32 file handles. No Windows hardware run. |
| Wasm | Node and headless Chromium with a local file and private profile | Build the [separate generator](../../targets/wasm/) with the staged x64 compiler and three checkout sources. Run standalone and `--runtime` modules. Each imports only `oil.emit_byte`. |

All four native project commands check the lock and discover tests.
The Unix drivers use `--must-use --strict-borrows` for the counter.
Windows uses the built-in `project` command. A separate install tests the
same compiler in direct source mode. Explicit file lists bypass lock
checking, so the verifier checks the lock itself and supplies a separate
entry point for the three known tests, including on Wasm.
Both Wasm modes reject `use receipt;` at
the first byte of input three. In a copy, replace the directive with
spaces and pass the sibling explicitly, preserving diagnostic offsets.

Use Python 3.11+, Node 18+ and executable temporary storage. A full run
also needs `llvm-readobj`, Wine with its matching wineserver, QEMU AArch64
with `-D` and `-strace`, and Chromium. Set `QEMU_AARCH64`, `WINE` or
`CHROME` to executable paths outside PATH. Set `LD_LIBRARY_PATH` if the
emulator needs local libraries. The verifier reuses the DIST-1 syscall and
PE import checks. QEMU traces constrain guest reads to relative paths and
record translated Linux calls for the Mac adapter. Empty search paths and
these probes do not sandbox arbitrary programs. Use trusted inputs.
