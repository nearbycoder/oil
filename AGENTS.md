# Working with Oil

Start by identifying the compiler and target. The same `.oil` extension is
used by several profiles. A successful playground run answers a different
question from a native build. Use the compiler that will ship the program.

## Choose a compiler

[Download and verify the native compiler](https://nearbycoder.github.io/oil/#start)
for a local `oil-demo` folder, or use a checkout as described below.
In a checkout, run commands from the repository root. Write each build to
a **new** path. Keep source files separate and in a stable order.

| Target | Compiler in a checkout or download | Feedback |
| --- | --- | --- |
| Linux x64 or ARM64 | `bootstrap/seeds/oil-linux-x64` or `bootstrap/seeds/oil-linux-arm64` | [Native syntax, effects and diagnostics](llms.txt), [builtin signatures](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/agent/builtins.json) |
| macOS on Apple silicon | `bootstrap/seeds/oil-macos-arm64` | Structured checks and native ARM64 Mach-O. Check the [Darwin runtime subset](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/targets/macos/README.md) before using an OS operation. |
| Windows x64 | [PowerShell install](https://nearbycoder.github.io/oil/?platform=windows#start) gives `oil-demo\oil.exe` | Plain `check` and `build` for the [PE console subset](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/targets/windows/README.md). Success is silent. A nonzero exit means stop. |
| Browser | [Oil Wasm generator](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/targets/wasm/README.md) | Standalone and `--runtime` have different memory, input and host contracts. Validate the generated module with its intended imports. |
| Rust CLI or playground | `target/release/oil` or the web editor | [Reference guide](llms-reference.txt). Use this profile for `describe`, `run`, `eval` and the reference formatter. |

The Linux driver emits Linux ELF for either CPU. Put `--target linux-arm64`
or `--target linux-x64` **after** `-o NEW`. Use the separate drivers for
other platforms. The [platform matrix](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/docs/platform-bootstrap.md) records
hardware, emulation and cross-build coverage.

## Check and run a first program

On Linux or Apple silicon the following uses a fresh directory. Expect
a successful JSON report and then `42`.

```sh
(
  set -eu
  case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
    Linux-aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
    Darwin-arm64) oil=bootstrap/seeds/oil-macos-arm64 ;;
    *) exit 1 ;;
  esac
  out=$(mktemp -d)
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
  .\oil-demo\oil.exe check .\oil-demo\hello.oil
  if ($LASTEXITCODE) { throw 'Check failed' }
  .\oil-demo\oil.exe build .\oil-demo\hello.oil -o $app
  if ($LASTEXITCODE) { throw 'Build failed' }
  & $app
}
```

## Edit a project without losing coverage

For a locked project on Linux or Apple silicon, start with a passing
baseline. These commands use the [two-package counter](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/examples/project/README.md)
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

1. Keep the ordered files and snapshot from [oagent](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/oagent/README.md).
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

## Pick a tool for the next edit

| Need | Use |
| --- | --- |
| Recheck one buffer repeatedly | [ocheck](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/ocheck/README.md) takes length-prefixed single-file requests up to 65,536 bytes. Inspect `--stats` for actual reuse. Use [olsp](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/olsp/README.md) for editor integration. |
| Trace dependencies, effects or tests | [osession](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/osession/README.md) serves JSON lines for one immutable snapshot. Follow `nextOffset` and restart after edits. Use [oeffects](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/oeffects/README.md) for call paths. |
| Find several errors or explain a call | Choose `check --json --all` for up to 32 diagnostics or `--detail` for the first. Use [ocycle](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/ocycle/README.md) on a cycle trace. Recheck after each repair. |
| Propose a guarded repair | [oheal](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/oheal/README.md) diagnoses and tests a locked project. [ofix](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/ofix/README.md) works on explicit files. Treat partial patches and unresolved diagnostics as unfinished. |
| Reduce context size | [ofmt](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/ofmt/README.md) emits compact text and a token map. Keep original bytes and comments. [ounmap](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/ounmap/README.md) maps a compact diagnostic back before editing. |
| Investigate an executable | Build with a fresh `--map` path on Linux. [oaddr](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/oaddr/README.md) resolves PCs, return addresses and instruction neighbors against the matching image. |

## Write code the checker can verify

- Prefer labeled record construction and updates. Qualify enum variants.
  Keep `private fn` definitions in their source file. Include library sources
  or load sibling modules with leading `use name;` declarations.
- Declare transitive effects. Match both result arms or propagate the same
  error type with `try`. Account for early exits before cleanup. Use
  `--must-use` and `--strict-borrows` where supported. Strict checking follows
  known origins. Independent overlapping slices and raw workspace writes
  can still alias.
- Guard the exact unsigned operands before subtraction or division. Choose
  signed types explicitly. Use checked ranges and handle out-of-range input.
  [Arrays](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/oarray/README.md) and [protocols](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/tools/oprotocol/README.md)
  currently use separate Oil-to-Oil tools. Compile the lowered source.
- Start from a working [HTTP service with persistent storage](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/examples/notes/README.md),
  [binary frames](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/lib/frames/README.md), [signed PCM mixer](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/examples/pcm/README.md)
  or [locked tile project](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/examples/tiles/README.md). Check the
  example's target before reusing its I/O code.

## Changing this repository

Run the affected component's verifier first. Use `scripts/verify.sh` for
the integrated Linux run and `scripts/pages.sh` for the published assets.
After changing the compiler, check self-rebuilds, refresh the
[builtin inventory](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/bootstrap/agent/README.md) and test successes and
rejections. Identify which target programs actually ran. Keep benchmark
inputs, checked outputs, repetitions and regressions with each comparison.
See the [0.2 ledger](https://github.com/nearbycoder/oil/blob/a256e5b7682895719a4d3b9e429f4fd13d52b119/docs/oil-0.2.md) for the remaining acceptance tests.
