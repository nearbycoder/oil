# Working with Oil 0.2.0

For the experimental release, pin `v0.2.0` and check the compiler against
the [release hashes](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/docs/releases/v0.2.0.md). The download manifest
reports the package version and exact Git revision. Keep the compiler,
target and flags with any diagnostic or benchmark you report.

Start by identifying the compiler and target. The same `.oil` extension is
used by several profiles. A successful playground run answers a different
question from a native build. Use the compiler that will ship the program.

## Choose a compiler

[Download and verify the native compiler](https://nearbycoder.github.io/oil/#start)
for a local `oil-demo` folder, or use a checkout as described below.
In a checkout, run commands from the repository root. Write each build to
a **new** path. Keep source files separate and in a stable order.

For automation, fetch the [download manifest](https://nearbycoder.github.io/oil/install.json).
Select an exact `target`, save the `revision` and verify `bytes` and `sha256`
before running the binary. On Linux or macOS, set the executable bit
with `chmod +x` on that file. In a fresh directory, save `example` as
`hello.oil` and pass `checkArgs` and then `buildArgs` as argument arrays.
Stop on a failed check. Save the report with the compiler revision.

| Target | Compiler in a checkout or download | Feedback |
| --- | --- | --- |
| Linux [x64](https://nearbycoder.github.io/oil/?platform=x64#start) or [ARM64](https://nearbycoder.github.io/oil/?platform=arm64#start) | `./oil-demo/oil` or the matching `bootstrap/seeds/oil-linux-*` | [Native syntax, effects and diagnostics](llms.txt), [builtin signatures](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/agent/builtins.json) |
| [macOS on Apple silicon](https://nearbycoder.github.io/oil/?platform=macos#start) | `./oil-demo/oil` or `bootstrap/seeds/oil-macos-arm64` | Structured checks and native ARM64 Mach-O. Check the [Darwin runtime subset](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/targets/macos/README.md) before using an OS operation. |
| Windows x64 | [PowerShell install](https://nearbycoder.github.io/oil/?platform=windows#start) gives `oil-demo\oil.exe` | The [PE console subset](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/targets/windows/README.md) accepts `check --json`. Read the first diagnostic and exit status. Omit `--all`, `--detail` and Linux safety flags. |
| Browser | [Oil Wasm generator](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/targets/wasm/README.md) | Standalone and `--runtime` have different memory, input and host contracts. Validate the generated module with its intended imports. |
| Rust CLI or playground | `target/release/oil` or the web editor | [Reference guide](llms-reference.txt). Use this profile for `describe`, `run`, `eval` and the reference formatter. |

The Linux driver emits Linux ELF for either CPU. Put `--target linux-arm64`
or `--target linux-x64` **after** `-o NEW`. Use the separate drivers for
other platforms. The [platform matrix](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/docs/platform-bootstrap.md) records
hardware, emulation and cross-build coverage.

For a machine-readable summary, use [`profile language`](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/agent/profile/README.md)
in a Linux checkout. It lists driver arguments, generic records, array
operations and limits for that revision. Check `result.optionSuccess`
in the selected dialect before returning an optional value. Use
`profile lookup NAME` for Linux builtin signatures.
Run the target compiler to verify the combination you plan to use.

## Check and run a first program

On Linux or Apple silicon, run this from the folder where you pasted
the install commands, alongside `oil-demo`. It also works at the root
of an Oil checkout, where it uses the matching seed. Expect a successful
JSON report and then `42`.

```sh
(
  set -eu
  oil=./oil-demo/oil
  if [ -d bootstrap/seeds ]; then
    case "$(uname -s)-$(uname -m)" in
      Linux-x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
      Linux-aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
      Darwin-arm64) oil=bootstrap/seeds/oil-macos-arm64 ;;
      *) exit 1 ;;
    esac
  fi
  out=$(mktemp -d)
  trap 'rm -rf "$out"' EXIT
  echo 'fn main() -> unit needs { stdout } { print(42) }' > "$out/main.oil"
  "$oil" check --json --all --must-use --strict-borrows "$out/main.oil"
  "$oil" build --must-use --strict-borrows "$out/main.oil" -o "$out/app"
  "$out/app"
)
```

On Windows, run this in PowerShell **after** the install demo. The demo
already created `hello.oil`. Use a fresh executable name.

```powershell
& {
  $app = Join-Path .\oil-demo ("app-" + [guid]::NewGuid() + ".exe")
  .\oil-demo\oil.exe check --json .\oil-demo\hello.oil
  if ($LASTEXITCODE) { throw 'Check failed' }
  .\oil-demo\oil.exe build .\oil-demo\hello.oil -o $app
  if ($LASTEXITCODE) { throw 'Build failed' }
  & $app
  if ($LASTEXITCODE) { throw 'Program failed' }
}
```

The download includes the compiler. For the libraries, examples and
project tools below, use an Oil source checkout at the same revision.

## Edit a project without losing coverage

For a locked project on Linux or Apple silicon, start with a passing
baseline. These commands use the [two-package counter](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/examples/project/README.md)
and need Bash.

```bash
project=bootstrap/examples/project
runner=bootstrap/tools/oproject/oproject
agent=bootstrap/tools/oagent/oagent
work=$(mktemp -d)
"$runner" test "$project" --timeout 5 > "$work/before.json"
"$agent" context "$project" Receipt
"$agent" context-position "$project" 2 4 24 --deps
"$runner" test "$project" --baseline "$work/before.json" --timeout 5
```

1. Keep the ordered files and snapshot from [oagent](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/oagent/README.md).
   Use positions for repeated private names. File indexes and byte offsets
   start at zero. Lines and UTF-8 byte columns start at one. Spans exclude
   the end byte. An ID is valid only for its snapshot.
2. Use `oagent label` **before** moving record fields. Use `rename-position`
   for one private helper. Give the tool the snapshot and a new patch path.
   Inspect source and lock changes. If a hash or old byte range differs,
   obtain a new snapshot and plan again.
3. For a manual edit, run `"$runner" test "$project" --unlocked --baseline "$work/before.json" --timeout 5`.
   Generate a candidate with `"$runner" lock "$project" > "$work/Oil.lock"`.
   Review it against `"$project/Oil.lock"` before updating the project.
   A stale lock can stop the check before compilation.
4. Run the locked baseline again. It detects missing tests. Use `--only NAME`
   separately for iteration. A private `test_*` helper is outside project
   test discovery. Validate behavior, exit status and failure paths on the
   actual target.

For repeated builds of the same snapshot, pass `--cache-dir "$work/cache"`
to [oproject](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/oproject/README.md) and inspect `cache.hit`
in its JSON. Tests still execute on a hit. For a first build after an edit,
the [measured projects](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bench/agent/project-edits-tail/README.md) built
faster without a cache.

## Pick a tool for the next edit

Use the [tool index](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/README.md) to choose a command and
the [library index](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/lib/README.md) to find source dependencies.
Run `bootstrap/tools/oilbox/oilbox list` with Python 3.8+ to discover
the [installable tools](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/oilbox/README.md) for this host.
Read `tools` in the `oil.tools.catalog.v1` response before choosing a mode.
The workflow below assumes the Linux checkout unless a tool lists another host.

| Need | Use |
| --- | --- |
| Recheck one buffer repeatedly | [ocheck](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/ocheck/README.md) takes length-prefixed single-file requests up to 65,536 bytes. Inspect `--stats` for actual reuse. Use [olsp](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/olsp/README.md) for editor integration. Append `--strict-borrows` to the `checked.sh` launcher for full borrow checks after each edit. |
| Trace dependencies, effects or tests | [osession](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/osession/README.md) serves JSON lines for one immutable snapshot. Follow `nextOffset` and restart after edits. Use [oeffects](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/oeffects/README.md) for call paths. |
| Find several errors or explain a call | Choose `check --json --all` for up to 32 diagnostics or `--detail` for the first. Use [ocycle](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/ocycle/README.md) on a cycle trace. Recheck after each repair. |
| Propose a guarded repair | Pass the same `--baseline "$work/before.json"` to [oheal](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/oheal/README.md) for diagnosis and repair. This catches tests lost before relocking. [ofix](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/ofix/README.md) works on explicit files. Review the proposed diff and rerun the full suite. |
| Reduce context size | [ofmt](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/ofmt/README.md) emits compact text and a token map. Keep original bytes and comments. [ounmap](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/ounmap/README.md) maps a compact diagnostic back before editing. |
| Investigate an executable | Build with a fresh `--map` path on Linux. [oaddr](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/oaddr/README.md) resolves PCs, return addresses and instruction neighbors against the matching image. |

## Write code the checker can verify

- Prefer labeled record construction and updates. Qualify enum variants.
  Keep `private fn` definitions in their source file. Include library sources
  or load sibling modules with leading `use name;` declarations.
- Declare transitive effects. Match both result arms or propagate the same
  error type with `try`. Account for early exits before cleanup. Use
  `--must-use` and `--strict-borrows` where supported. Strict checking follows
  known origins. If a helper borrows one parameter while writing through
  another, pass [distinct origins](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/borrow-conflicts/README.md).
  On Linux and Apple silicon, the compiler also rejects [direct writes
  when it can determine both byte ranges](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/strict-spans/README.md).
  For example, after `borrow v = packed_slice(14, 4);`, `put_cell(2, 66)`
  would write bytes 16 through 23 and overlap the loan. The check also
  follows [known slice fields and selected payloads](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/field-spans/README.md)
  through copies, updates, `match` and `try`. With known bounds it can
  also reject a [helper write](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/helper-loans/README.md),
  a [copy](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/helper-copies/README.md) or a write through
  a [result carrying a slice](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/pair-spans/README.md).
  Watch where a write takes effect. Finish the loan before
  [`capture_end()`](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/capture-loans/README.md) commits
  captured bytes or [`run`](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/deferred-loans/README.md)
  invokes a writer. The checker follows up to [two fixed stores](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/helper-stores/README.md),
  [local address aliases](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/helper-alias/README.md) and
  [known capture commits across calls](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/capture-relay/README.md).
  Further stores and unresolved destinations or output counts can escape it.
- A borrow reads the current bytes. End it before reusing the buffer.
  For an immutable copy, include [snapshot.oil](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/lib/snapshot/snapshot.oil)
  and call `snapshot_take_packed(start, size, scratch, capacity)`.
  The first two arguments are bytes. The last two are cells. Reserve at
  least two scratch cells per source byte in a disjoint range, handle
  the result and [budget the arena](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/lib/snapshot/README.md).
  Run [oloan](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/oloan/README.md) after the compiler to check
  for overlapping writes through helpers. Use `--deny-unknown` to stop
  when it cannot establish the destination. Review those cases separately.
- When a lookup can fail or return no value, use
  [`result<option<u64>, u64>`](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/result-options/README.md).
  `ok(some(0))` returns zero, `ok(none)` reports absence and `err(i)`
  reports an error. After `let item = try lookup(i);`, match `some` and
  `none` on `item`. The success can hold `u64`, `bool` or `bytes`. The error
  must be `u64`. Try the [portable lookup](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/result-options/lookup.oil)
  on Linux, Apple silicon, Windows x64 or Wasm. On Linux, the
  [frame reader](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/lib/frames/examples/lengths.oil) uses this
  distinction for an empty message, end of input and a truncated message.
- For an optional field in a [generic record](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/generic-options/README.md),
  declare `record Box<T>(item: option<T>);`. Use `Box(some(false))`
  or supply a type for absence with `let b: Box<bool> = Box(none);`.
  Only `u64`, `bool` and `bytes` can fill that parameter. The
  [same program](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/portable/generic-option.oil) distinguishes
  unknown, off and on across Linux, Apple silicon, Windows x64 and both
  Wasm modes. Use concrete function signatures such as `Reading<bool>`
  when targeting Windows or Wasm. See the [shared cases](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/generic-cross/README.md).
- On Linux, use `if end > start { 42 / (end - start) } else { 0 }` with
  the same unsigned locals. A weak `>=` guard admits zero. Choose signed
  types explicitly and handle out-of-range input.
- On Linux, Apple silicon, Windows x64 and Wasm, use
  [native fixed arrays](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/native-arrays/README.md)
  for one to eight unsigned words. `let a: [u64; 2] = [10, 32];` allows
  `a[1]`. To [update a copy](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/array-with/README.md), write
  `let b = array_with(a, 1, 42);`. Now `b[1]` is 42 and `a[1]` is still 32.
  Brackets and `array_with` take constant indices.
- For an index known only at runtime, [`array_get(b, i)`](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/array-get/README.md)
  returns `ok(value)` or `err(i)`. To update one through seven words,
  [`array_set(b, i, x)`](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/array-set/README.md) returns
  `ok(copy)` or `err(i)`. The replacement runs even on a miss. Handle
  both cases with `match` or propagate the full index with `try`.
  See the [seat reservations](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/examples/seat-map/README.md)
  for handling a failed update without losing prior state.
- For [optional elements](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tests/option-arrays/README.md), use
  `let a: [option<u64>; 2] = [none, some(0)];`. Reading with `array_get`
  gives `ok(none)`, `ok(some(0))` or `err(i)` for a missing reading, zero
  or an invalid index. Each element takes two words. Up to four fit in
  an array and up to three in the result of `array_set`. The payload
  can also be `bool` or `bytes`. See the [charge board](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/examples/charge-board/README.md).
  Use [oarray](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/oarray/README.md) for arrays of records or local
  constant aliases in fixed indices.
  [Protocols](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/tools/oprotocol/README.md) also require lowering.
- Keep the [model replay](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/models/README.md) name and revision
  stable across fixes. `oagent` refuses model renames because saved replays
  contain the name. Bump the revision when the meaning of events changes.
- Start from a working [HTTP service with persistent storage](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/examples/notes/README.md),
  [binary event counter](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/examples/event-counts/README.md),
  [recoverable frame reader](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/examples/framed-recovery/README.md),
  [framed sensor](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/examples/framed-sensor/README.md), [signed PCM mixer](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/examples/pcm/README.md)
  or [locked tile project](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/examples/tiles/README.md). Check the
  example's target before reusing its I/O code.

## Changing this repository

Run the affected component's verifier first. Use `scripts/verify.sh` for
the integrated Linux run and `scripts/pages.sh` for the published assets.
After changing the compiler, check self-rebuilds, refresh the
[builtin inventory](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/bootstrap/agent/README.md) and test successes and
rejections. Identify which target programs actually ran. Keep benchmark
inputs, checked outputs, repetitions and regressions with each comparison.
See the [0.2 release ledger](https://github.com/nearbycoder/oil/blob/7f8c078f3cdfca4fc3184e1ba5fbecab2998840d/docs/oil-0.2.md) for verified cases and open limits.
