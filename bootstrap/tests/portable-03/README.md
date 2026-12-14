# HOST-2 portable corpus

Run the [library](../../lib/portable/) and [migration](migrate.oil)
against the six shipping entries in the [HOST-1 matrix](../../agent/capabilities/matrix.json).
From the repository root on Linux x64 or ARM64, use Python 3.9+, Git,
tar, Bash, Node, QEMU for the other Linux CPU and Wine with x64 support.
Set `QEMU_X86_64` instead of `QEMU_AARCH64` on ARM64. The executables
can also be on PATH. Set any library paths the runners require.

```sh
work=$(mktemp -d)
QEMU_AARCH64=/usr/bin/qemu-aarch64 WINE=/usr/bin/wine \
  python3 -IB bootstrap/tests/portable-03/verify.py --require-all --report "$work/run.json"
```

Each run uses fresh temporary output directories and private Wine prefixes.
Without a runner, the verifier still compiles the corresponding images
and checks rejections. **`--require-all` fails if any program did not run.**
Any unexpected compiler, diagnostic, output or exit status fails the gate
in both modes. The optional report path must be new.

## What runs

[drivers.py](drivers.py) resolves `v0.2.0` to the commit pinned by HOST-1,
extracts the tagged sources into a temporary tree and checks the three
seeds and rebuilt PE compiler against the [release sizes and hashes](../../../docs/releases/v0.2.0.md).
It checks the checkout seeds against [SHA256SUMS](../../SHA256SUMS).
Each generation builds its own PE and Wasm compilers from its own Oil
sources. Each receives the same archived control bytes and library cases.

| Target | Compiler and execution | Fixture flags |
| --- | --- | --- |
| Linux x64, Linux ARM64 | Matching seed and ELF, native on the host CPU and QEMU on the other | `check --json --must-use --strict-borrows`, `build --must-use --strict-borrows`, then `--target` after the output |
| macOS ARM64 | Signed Mach-O seed and programs via the [Darwin adapter](../../targets/macos/verify_shared.py), with QEMU on x64 | Same strict flags as Linux, no target argument |
| Windows x64 | PE compiler and PE programs under Wine | `check --json`, `build` |
| Wasm, Wasm runtime | Linux-hosted generator and [Node host](../portable/run.mjs) | `--locations`, with `--runtime` for the second mode |

The adapter verifies signatures and translates Darwin calls on Linux.
Wine and Node exercise the PE console and Wasm host contracts. Physical
Apple silicon, Windows hardware and browser execution remain separate
checks. Intel Mac and the Rust reference dialect are outside the six rows.

## Evidence and migration checks

* [verify.py](verify.py) obtains five unchanged programs from the isolated
  tag, verifies their HOST-1 digests and compares output with the pinned
  oracles. They cover generic optional fields, slice results, checked
  indexing, record layout and typed errors.
* Both generations run the same [text](text.oil), [binary](binary.oil),
  [collection](collection.oil), [stream](stream.oil) and [time](time.oil)
  cases against fixed `.out` bytes. They cover malformed and overflowing
  decimal input, short writes and unchanged bytes, a full collection,
  retried I/O, a partial final word and failed clock samples.
* On current drivers, the [Mac starter's shared model](../../tools/omac/mac-app/src/timer.oil)
  receives a test clock. All six targets run the portable entry and its
  three model tests without the AppKit source or any SDK. The separate
  [installation replay](../install-03/) also checks the package locks.
* The sole intentional change to a selected HOST-1 probe is
  `lang.option-array-field`. The verifier pins the 0.2 rejection separately
  and the current drivers build and run it. The tag also rejects the first
  array in [the map](../../lib/portable/map.oil).
  Current drivers run [map.oil](map.oil) and [migrate.oil](migrate.oil)
  and reject a [wrong generic substitution](bad-layout.oil). The
  [migration guide](../../lib/portable/#migrate-a-02-collection) explains
  when to keep the split arrays and how to adopt the returned copy.
* HOST-1 supplies the `os.stdin-byte` and `os.clock` expectations, missing
  `native` and `stdout` checks and a too-wide optional array update.
  [missing-native.oil](missing-native.oil) tests a transitive requirement
  after a UTF-8 literal. The verifier checks the exact file, one-based
  line and byte column, zero-based file offset and combined offset with
  one inserted LF between inputs. These are point diagnostics. Windows
  locates this error at the first argument, other drivers at the call.
  Wasm emits an input number and text. HOST-1 supplies its code mapping.
  Each rejected build must exit 2 with exact stderr, empty stdout and no image.

The `oil.portable.run.v1` report includes the checkout revision, baseline
commit, matrix digest, driver arguments, compiler hashes, execution modes,
ordered source digests, image and stdout hashes, and verified diagnostics.
`guide.api` and `guide.examples` contain the public declarations, source
order, runnable callers and expected stdout extracted from this run.
The `lib-` prefix distinguishes staged library files from same-named
callers. Use a clean checkout for revision-specific evidence.
