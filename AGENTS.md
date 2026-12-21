# Working with Oil 0.4

Pin `v0.4.2` for the experimental release. Verify a download against the
[release hashes](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/docs/releases/v0.4.2.md) or use the matching
[checkout hashes](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/SHA256SUMS).
For a new Linux app, use [odriver](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/odriver/README.md)
with `new DIR --template cli`, `api` or `desktop`, then `dev DIR --checked`.
The [browser lab](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/site/lab/README.md) runs the self-hosted Wasm compiler.
The embedded homepage editor uses the Rust reference compiler.

For a [native Mac app](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/docs/mac-apps.md), use the verified Apple silicon
`omac` from v0.4.2 or the matching source checkout. In a checkout put
`bootstrap/tools/omac` on PATH and set `OMAC_REVISION` to the full pinned
commit. With Command Line Tools installed, run `omac doctor` and
`omac new Timer --template mac-app` with optional `--menu-bar` and
`--crude`. Run `omac dev Timer --checked` and click a button before
expanding the UI. Keep one portable model with an injected clock. Review
both locks after changing a shared file.

The download manifest reports the package version and exact Git revision.
Keep the compiler, target and flags with any diagnostic or benchmark you report.

Start by identifying the compiler and target. Check with the compiler
that will ship the program.
For a locked source project, start with [ochange](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ochange/README.md)
to find callers, plan an edit and review its inverse.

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
| Linux [x64](https://nearbycoder.github.io/oil/?platform=x64#start) or [ARM64](https://nearbycoder.github.io/oil/?platform=arm64#start) | `./oil-demo/oil` or the matching `bootstrap/seeds/oil-linux-*` | [Native syntax, effects and diagnostics](llms.txt), [builtin signatures](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/agent/builtins.json) |
| [macOS on Apple silicon](https://nearbycoder.github.io/oil/?platform=macos#start) | `./oil-demo/oil` or `bootstrap/seeds/oil-macos-arm64` | Structured checks and native ARM64 Mach-O. Check the [Darwin runtime subset](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/targets/macos/README.md) before using an OS operation. |
| Windows x64 | [PowerShell install](https://nearbycoder.github.io/oil/?platform=windows#start) gives `oil-demo\oil.exe` | The [PE console subset](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/targets/windows/README.md) accepts `check --json`. Read the first diagnostic and exit status. Omit `--all`, `--detail` and Linux safety flags. |
| Browser | [Oil Wasm generator](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/targets/wasm/README.md) | Standalone and `--runtime` have different memory, input and host contracts. Validate the generated module with its intended imports. |
| Rust CLI or playground | `target/release/oil` or the web editor | [Reference guide](llms-reference.txt). Use this profile for `describe`, `run`, `eval` and the reference formatter. |

For [C, C++ or Python callers](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/docs/native-objects.md), build the reference
CLI from a checkout with object support. Check `target/release/oil describe`
for `profile` equal to `reference` and `targets.object.abi` equal to `oil.c.v1`.
For `export native fn` with byte inputs, also require
`targets.object.borrowedBytes` to be `true`. Pass a read-only buffer
and its exact byte count for each span. Keep the buffer alive for the call.
For [record results](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/docs/native-objects.md#return-a-material-record),
require `targets.object.recordResults` to be `true`. The checkout profile
lists this under `drivers.rust.nativeExports.recordResults`. Allocate the
generated `oilc_result_NAME` type and pass its address and exact size.
Read the fields only on a return of 1.
Record the checkout revision. The package version alone is insufficient.
Generate `--target header` and `--target object` from the same checked
sources. These CLI targets are outside the v0.4.2 release and the native
compiler downloads.

For [binary32 camera easing](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/docs/native-objects.md#ease-a-camera-move),
check `targets.object.binary32.module` for `lib/float32.oil`. Put that
module beside your Oil file and import it with `use float32;`. The
reference library carries IEEE 754 bits in `u32`. Validate the width of
each `u64` input and check finiteness if your application requires it.
Compare output bits from `eval` with those from the linked object.

For [Linux section cleanup](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/docs/native-objects.md#linux-section-cleanup),
check `targets.native.gcSections` in the reference CLI's `describe` output.
When true, use `targets.native.gcSectionsFlag` to opt in on an executable
build. Linux object builds already use separate sections. The final host
link decides which sections to keep. Test dynamically discovered symbols
and registration tables after linking.

The Linux driver emits Linux ELF for either CPU. Put `--target linux-arm64`
or `--target linux-x64` **after** `-o NEW`. Use the separate drivers for
other platforms. The [platform matrix](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/docs/platform-bootstrap.md) records
hardware, emulation and cross-build coverage.

For a machine-readable summary, use [`profile language`](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/agent/profile/README.md)
in a Linux checkout. It lists driver arguments, generic records, array
operations and limits for that revision. Select `drivers[driver].dialect`
and read its `result.optionSuccess` and `result.genericRecord` entries
under `dialects`. Use `profile lookup NAME` for Linux builtin signatures.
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

For offline builds, the separate [driver manifest](https://nearbycoder.github.io/oil/drivers.json)
lists [odriver](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/odriver/README.md) for both Linux CPUs
and [omac](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/omac/README.md) for Apple silicon. Verify
its revision, target, size and hash too. Use `odriver test PROJECT` with
a locked vendored project. On Apple silicon use `omac test PROJECT`.
Windows x64 includes [project commands](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/targets/windows/README.md#locked-projects)
in the compiler. Use `oil.exe project test PROJECT -o NEW.exe` and run
the emitted test suite. Try the [portable project](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/readings/README.md)
on each platform. The examples below use a matching checkout.

## Plan and reverse a locked edit

Use [ochange](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ochange/README.md) with Python 3.8+ and
Bash on Linux or Apple silicon. The app needs `main` and at most 2 MiB
of combined source. Planning runs both full test suites on the host.
Use trusted inputs and keep `OCHANGE_DIR` private and outside the project.
This example tries a [speed limit](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/omigrate/speed-limit.json)
on a disposable copy. A missing cap keeps the schedule and zero closes
the route.

```shell
(
  set -eu
  c=bootstrap/tools/ochange/ochange
  demo=bootstrap/tools/omigrate
  work=$(mktemp -d)
  export OCHANGE_DIR="$work/store"
  project="$work/app"
  cp -R "$demo/route" "$project"
  read_field() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
  "$c" inspect "$project" > "$work/start.json"
  before=$(read_field snapshot < "$work/start.json")
  "$c" page "$project" "$before" refs routes::Route --budget 4096
  "$c" plan "$project" "$before" < "$demo/speed-limit.json" > "$work/plan.json"
  sha=$(read_field planSha256 < "$work/plan.json")
  after=$(read_field after < "$work/plan.json")
  "$c" show "$sha" diff --budget 8192 > "$work/diff.json"
  read_field text < "$work/diff.json"
  "$c" validate "$project" "$before" "$sha"
  "$c" apply "$project" "$before" "$sha"
  bootstrap/tools/oproject/oproject build "$project" --must-use --strict-borrows -o "$work/run"
  "$work/run"
  "$c" rollback "$project" "$after" "$sha"
  diff -ru "$demo/route" "$project"
)
```

The program prints `12` twice. A cap of 16 leaves the scheduled speed
of 12 unchanged. The final comparison should be empty.

For your own edit, stop before `apply` and review the source, lock, effects
and tests. Repeat each
`page` or `show` with `--cursor NEXT` while `next` is non-null. The
plan digest identifies the saved evidence. The two snapshot hashes
identify the required input for apply and rollback respectively.
Reinspect and replan if the inputs change. After an interruption use
[`omigrate recover PROJECT`](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/omigrate/README.md).
Keep other writers away during publication.

For the larger [Crossing migration](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/transit/migration/README.md),
check the independent replay as well. A passing project suite can miss
a wrong cap.

## Keep test coverage through a manual edit

For a locked project on Linux or Apple silicon, start with a passing
baseline. These commands use the [two-package counter](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/project/README.md)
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

1. Keep the ordered files and snapshot from [oagent](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oagent/README.md).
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
to [oproject](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oproject/README.md) and inspect `cache.hit`.
Tests still execute on a hit. Across edits, [oinvalidate](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oinvalidate/README.md)
compares affected declarations and tests. On Linux [obuild](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/obuild/README.md)
can reuse eligible compiled functions from the previous build.

## Pick a tool for the next edit

Use the [tool index](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/README.md) to choose a command and
the [library index](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/lib/README.md) to find source dependencies.
Run `bootstrap/tools/oilbox/oilbox list` with Python 3.8+ to discover
the [installable tools](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oilbox/README.md) for this host.
Read `tools` in the `oil.tools.catalog.v1` response before choosing a mode.
The workflow below assumes the Linux checkout unless a tool lists another host.

| Need | Use |
| --- | --- |
| Package an app on Linux | [oil](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oil/README.md) runs checked tests, vendors pinned local libraries and creates a distributable archive. |
| Package an Apple silicon app | [omac](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/omac/README.md) tests `Oil.pack`, checks `App.pack`, links AppKit and signs a local bundle with `omac bundle DIR --release`. Read `omac api --appkit` for the checked callback and control types. |
| Run a shared local board | [Relay](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/relay/README.md) connects a browser and a Crude desktop app to one Oil store. See the [Linux quick start](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/relay/START.md) or [HTTPS deployment](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/relay/deploy/README.md). |
| Lower workspace declarations | [oextend](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oextend/README.md) lowers named workspace declarations and other extensions for older compilers. Use native syntax where the target supports it. |
| Build an HTTP service | [oapi](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oapi/README.md) generates a client, routes, JSON codecs and OpenAPI from records. The [notebook](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/notebook/README.md) includes a single-writer store. |
| Change a public symbol | [ochange](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ochange/README.md) plans renames, signature edits and [variant changes](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ovariant/README.md). Use `--checked` on the plan and its replay. Review `show PLAN_SHA affected` and `show PLAN_SHA inverse`. |
| Rerun affected tests | [otest](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/otest/README.md) remembers a successful baseline in a private state directory. Run `--full` before shipping. |
| Navigate a locked application | [ocontext03](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ocontext03/README.md) serves JSON pages for a checked snapshot. On Linux [oprojls](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oprojls/README.md) checks unsaved project drafts and serves the same index. LSP positions start at zero and default to UTF-16. |
| Check a proposed API change | [otransaction](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/otransaction/README.md) validates exact replacements and returns a reverse request. [ointerface](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ointerface/README.md) checks a provider against a consumer's saved contract on Linux. |
| Recheck one buffer repeatedly | [ocheck](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ocheck/README.md) takes length-prefixed single-file requests up to 65,536 bytes. Inspect `--stats` for actual reuse. Use [olsp](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/olsp/README.md) for editor integration. Append `--strict-borrows` to the `checked.sh` launcher for full borrow checks after each edit. |
| Trace dependencies, effects or tests | [osession](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/osession/README.md) serves JSON lines for one immutable snapshot. Follow `nextOffset` and restart after edits. Use [oeffects](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oeffects/README.md) for call paths. |
| Find several errors or explain a call | Choose `check --json --all` for up to 32 diagnostics or `--detail` for the first. Use [ocycle](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ocycle/README.md) on a cycle trace. Recheck after each repair. |
| Propose a guarded repair | Pass the same `--baseline "$work/before.json"` to [oheal](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oheal/README.md) for diagnosis and repair. This catches tests lost before relocking. [ofix](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ofix/README.md) works on explicit files. Review the proposed diff and rerun the full suite. |
| Reduce context size | [ofmt](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ofmt/README.md) emits compact text and a token map. Keep original bytes and comments. [ounmap](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/ounmap/README.md) maps a compact diagnostic back before editing. |
| Investigate an executable | Build with a fresh `--map` path on Linux. [oaddr](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oaddr/README.md) resolves PCs, return addresses and instruction neighbors against the matching image. |

## Write code the checker can verify

- Prefer labeled record construction and updates. Qualify enum variants.
  Keep `private fn` definitions in their source file. Include library sources
  or load sibling modules with leading `use name;` declarations.
- Declare transitive effects. Match both result arms or propagate the same
  error type with `try`. Account for early exits before cleanup. On Linux
  and Apple silicon, use `--must-use --strict-borrows` on check and build.
  For a stronger check, replace those flags with [`--checked`](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/helper-lifetimes/README.md).
  It enables both and rejects tracked writes when it cannot prove they
  miss the borrowed bytes. This can reject code that would write to a
  disjoint range at runtime.
- Keep a borrowed range disjoint from writes, including through helpers.
  After `borrow v = packed_slice(14, 4);`, `put_cell(2, 66)` would write
  bytes 16 through 23 and overlap the loan. On Linux, guard [transfer
  lengths](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/dynamic-writes/README.md) and check [forwarded
  destinations](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/alias-flow/README.md) at the call site.
  End loans before [`capture_end()`](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/output-loans/README.md)
  commits captured bytes, [`run`](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/deferred-loans/README.md)
  invokes a writer or [`region_reset`](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/region-loans/README.md)
  clears the owner. The analysis has bounded storage. Review indirect
  callbacks, later deferred steps and changes to the regions library separately.
- A borrow reads the current bytes. End it before reusing the buffer.
  For an immutable copy, include [snapshot.oil](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/lib/snapshot/snapshot.oil)
  and call `snapshot_take_packed(start, size, scratch, capacity)`.
  The first two arguments are bytes. The last two are cells. Reserve at
  least two scratch cells per source byte in a disjoint range, handle
  the result and [budget the arena](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/lib/snapshot/README.md).
  Run [oloan](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oloan/README.md) after the compiler to check
  for overlapping writes through helpers. Use `--deny-unknown` to stop
  when it cannot establish the destination. Review those cases separately.
- When a lookup can fail or return no value, use
  [`result<option<u64>, u64>`](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/result-options/README.md).
  `ok(some(0))` returns zero, `ok(none)` reports absence and `err(i)`
  reports an error. After `let item = try lookup(i);`, match `some` and
  `none` on `item`. The success can hold `u64`, `bool` or `bytes`. The error
  must be `u64`. Try the [portable lookup](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/result-options/lookup.oil)
  on Linux, Apple silicon, Windows x64 or Wasm. On Linux, the
  [frame reader](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/lib/frames/examples/lengths.oil) uses this
  distinction for an empty message, end of input and a truncated message.
- For an optional field in a [generic record](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/generic-options/README.md),
  declare `record Box<T>(item: option<T>);`. Use `Box(some(false))`
  or supply a type for absence with `let b: Box<bool> = Box(none);`.
  Only `u64`, `bool` and `bytes` can fill that parameter.
- For [array fields](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/route-cross/README.md), use
  `record Stops<T>(values: [option<T>; 2]);`. In a constructor,
  `Stops([none, some(42)])` infers `Stops<u64>`. Annotate an empty
  value with `let s: Stops<bool> = Stops([none, none]);`. Internal calls
  can use `result<Stops<u64>, Stops<bytes>>`. Each record has up to
  eight fields. With an array field it fits 16 words, or 15 in a result
  arm. Without arrays those limits are eight and seven. The [Linux
  service plan](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/route-effects/README.md) passes a concrete
  route through deferred handlers.
- On Linux, use `if end > start { 42 / (end - start) } else { 0 }` with
  the same unsigned locals. A weak `>=` guard admits zero. Choose signed
  types explicitly and handle out-of-range input. For [binary32](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/lib/float32/README.md),
  use `u32` bit patterns and include `exact.oil` alongside `float32.oil`
  when integer conversions must reject precision loss.
- For [signed positions](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/signed-native/coordinates.oil)
  in Oil 0.4.1 use `cell_i64(i)` and `put_cell_i64(i, value)` with
  `needs { native }`. Indices remain unsigned. The store returns its
  signed input. Rule out the minimum `i64` before negating a loaded value.
  [Try a quarter turn in Wasm](https://nearbycoder.github.io/oil/lab/?example=turn).
- Linux and Apple silicon can schedule [block cleanup](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/native-cleanup/README.md)
  with `on_exit restore();`. Calls run in reverse registration order on block
  exit. Arguments are evaluated at registration. A sliced argument keeps
  its backing storage. Process termination can still bypass cleanup.
- [Generic enums](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/native-enums/README.md) can include bare
  tags. For `enum Reading<T> { Open(T), Closed }`, give `Reading.Closed`
  a type context such as the function's `Reading<u64>` return type.
  In [interpolated output](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/native-interpolation/README.md),
  use `print(f"Stop {i}")` and double literal braces. For a saved string
  on Linux use `format(start, capacity, f"...")` and handle its result.
- On Linux, Apple silicon, Windows x64 and Wasm,
  [collection loops](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/native-iteration/README.md) visit
  fixed arrays, arrays of options, strings and slices. Use
  `for i, value in items` or `for value in items`. A slice stays borrowed
  throughout the body. Byte strings yield individual bytes.
- On Linux, Apple silicon, Windows x64 and Wasm, use
  [native fixed arrays](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/native-arrays/README.md)
  for one to eight unsigned words. `let a: [u64; 2] = [10, 32];` allows
  `a[1]`. To [update a copy](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/array-with/README.md), write
  `let b = array_with(a, 1, 42);`. Now `b[1]` is 42 and `a[1]` is still 32.
  Brackets and `array_with` take constant indices.
- For an index known only at runtime, [`array_get(b, i)`](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/array-get/README.md)
  returns `ok(value)` or `err(i)`. To update one through seven words,
  [`array_set(b, i, x)`](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/array-set/README.md) returns
  `ok(copy)` or `err(i)`. The replacement runs even on a miss. Handle
  both cases with `match` or propagate the full index with `try`.
  See the [seat reservations](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/seat-map/README.md)
  for handling a failed update without losing prior state.
- For [optional elements](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tests/option-arrays/README.md), use
  `let a: [option<u64>; 2] = [none, some(0)];`. Reading with `array_get`
  gives `ok(none)`, `ok(some(0))` or `err(i)` for a missing reading, zero
  or an invalid index. Each element takes two words. Up to four fit in
  an array and up to three in the result of `array_set`. The payload
  can also be `bool` or `bytes`. See the [charge board](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/charge-board/README.md).
  Use [oarray](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oarray/README.md) for arrays of records or local
  constant aliases in fixed indices.
  For [protocols](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/tools/oprotocol/README.md), lower with
  `oprotocol --specialize` to select instances at typed calls, then
  check the emitted Oil.
- Keep the [model replay](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/models/README.md) name and revision
  stable across fixes. `oagent` refuses model renames because saved replays
  contain the name. Bump the revision when the meaning of events changes.
- Start from a working [HTTP service with persistent storage](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/notes/README.md),
  [binary event counter](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/event-counts/README.md),
  [recoverable frame reader](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/framed-recovery/README.md),
  [framed sensor](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/framed-sensor/README.md), [signed PCM mixer](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/pcm/README.md)
  or [locked tile project](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/examples/tiles/README.md). Check the
  example's target before reusing its I/O code.

## Changing this repository

Run the affected component's verifier first. Use `scripts/verify.sh` for
the integrated Linux run and `scripts/pages.sh` for the published assets.
After changing the compiler, check self-rebuilds, refresh the
[builtin inventory](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bootstrap/agent/README.md) and test successes and
rejections. Identify which target programs actually ran. Keep benchmark
inputs, checked outputs, repetitions and regressions with each comparison.
See the [0.4 release notes](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/docs/releases/v0.4.2.md) for verified cases
and open limits. The [blind agent study](https://github.com/nearbycoder/oil/blob/8d619073d4ea267705195121b307b5116b51d9e2/bench/agent/external/README.md)
is deferred. Replay results alone cannot establish agent efficiency.
