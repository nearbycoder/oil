# Platform bootstrap checks

## Mac apps in 0.4.2

The [Mac app driver](mac-apps.md) at
[`81fd199a`](https://github.com/nearbycoder/oil/commit/81fd199a47bacfc1f0299d2e4f506ea45b1c25fa)
ran on an Apple M6 with macOS 27.3, Command Line Tools and SDK 27.2.
The Mac seed and Linux x64 seed produced the same `omac`. Tests checked
all four starter variants, ARM64 relocations, application launch,
callbacks, signed coordinates, native controls and the Crude surface.
The suite mounted a disk image and replaced a disposable installation
through Sparkle 2.11.0. See [measurements](../bench/agent/mac-app/)
and [remaining distribution checks](mac-apps.md#verification).

The [portable model](../bootstrap/tools/omac/mac-app/src/timer.oil)
also runs with Linux x64, emulated Linux ARM64, the Darwin adapter, Wine
and both Wasm modes. AppKit stays on Apple silicon. The matrix below
describes the earlier 0.4.0 and 0.4.1 checks.

## Oil 0.4.0 and 0.4.1

Use [the installation replay](../bootstrap/tests/install-03/) for the
exact revision in `install.json` and `drivers.json`. It rebuilds all seven
downloads. Each native tool runs twice in separate temporary directories.
The [portable readings project](../bootstrap/examples/readings/) exercises
generic enums, collection loops and interpolated output. The stock counter
also checks a broken edit, a failing test and a repair.

| Platform | Compiler and project tool | Execution during 0.4 development |
| --- | --- | --- |
| Linux x64 | ELF seed and [odriver](../bootstrap/tools/odriver/) | Native Linux. The driver can execute a suite directly or emit a runner. |
| Linux ARM64 | ELF seed and odriver | QEMU user mode. Run the emitted suite under QEMU. Each Linux compiler reproduced both Linux seeds. |
| Apple silicon | Mach-O seed and [omac](../bootstrap/tools/omac/) | ARM64 instructions under QEMU via the Linux syscall adapter. Checked layouts, ad hoc signatures and emitted runners. This replay used the adapter. See the 0.4.2 hardware run above. |
| Windows x64 | [PE console compiler](../bootstrap/targets/windows/#locked-projects) with `project` commands | Wine on Linux with a private prefix. No Unix checking flags or hardware run. |
| WebAssembly | [Oil generator](../bootstrap/targets/wasm/) in standalone and runtime modes | Node and Chromium. The [browser lab](../site/lab/) runs the compiler itself as a Wasm module. |
| Intel Mac | Experimental [x64 target](../bootstrap/targets/macos-x64/) | Linux adapter only. No downloadable compiler. |

The [Rust reference](../llms-reference.txt) remains a distinct profile.
Check each target's documented limits before sharing source. All native
downloads use the Oil frontend. The Rust reference also builds both Linux
seeds from source for byte comparison.

## Oil 0.3.0

The [release notes and checksums](releases/v0.3.0.md) identify four
compilers and two standalone Linux project drivers. Match the target
against the [capability matrix](../bootstrap/agent/capabilities/) before
choosing language features. Intel Mac is experimental and has no release
download.

### Release checks

| Platform | Execution and limits |
| --- | --- |
| Linux x64 and ARM64 | The native x64 and QEMU ARM64 compilers each reproduced both seeds with strict flags and with `--checked`. The Rust reference build also reproduced both. [odriver](../bootstrap/tools/odriver/) runs a locked project offline. Under QEMU use an emitted test runner if the host lacks binary format registration. |
| Apple silicon | On macOS 27.3 the signed compiler reproduced itself and both Linux seeds. The native bundle exercised imports, I/O, 216 loops, five native tools, 35 Linux comparisons and a locked package. The runtime supports checked writes but lacks the Linux service APIs. |
| Windows x64 | Windows 10.0.26200.9974 passed 306 bundled cases, 26 portable executions, 122 portable rejections, six JSON successes and 51 JSON rejections. The PE console compiler accepts generic record results but lacks Linux borrow and result-use flags. |
| WebAssembly | Both Linux generators verified 690 modules, 4,742 rejections and capacity boundaries. The two Node modes and Chromium installation replay use Oil-generated modules. The playground uses the separate Rust reference compiler. |
| Intel Mac | Experimental cross-build and adapted Linux execution only. It remains outside the release downloads and required hardware checks. |

The [portable corpus](../bootstrap/tests/portable-03/) compared v0.2.0
and 0.3 on all six shipping configurations. It recorded 150 executions
and 78 expected rejections. The [record layout suite](../bootstrap/tests/route-cross/)
ran 30 compatibility controls, 42 direct executions and 731 negative
builds. These suites use Linux x64, QEMU ARM64, the Darwin adapter, Wine
and Node. For the [migrated application](../bootstrap/examples/transit/migration/)
the cross-built command and observer also ran on physical Apple silicon
and Windows x64. All 12 replay inputs matched, including invalid data.

## Earlier platform evidence

The following sections record earlier checks through 0.2.0. Counts belong
to those revisions. See the [0.2 release](releases/v0.2.0.md) for its hashes.

At `08aa53d3` Apple silicon and Windows x64 each rebuilt the
[Linux seeds](../bootstrap/SHA256SUMS) byte for byte on hardware.
Intel Mac support remains experimental. Its Linux syscall adapter
provides a nonblocking check of the emitted code.

The [Linux driver](../bootstrap/oil.oil)
accepts `linux-x64` and `linux-arm64` after `--target`. The other targets
use separate drivers. A self-build below means that a generated compiler
ran and rebuilt its own Oil sources.

## Verified scope

The cross-builds ran on Linux x64 hardware and Linux ARM64 under QEMU. Set
`QEMU_AARCH64` to the emulator path on Linux x64 to repeat both sides.
The linked scripts also report skipped runners.

| Target | Generator checks | Execution and rebuilds |
| --- | --- | --- |
| [Linux x64 and ARM64](../bootstrap/tests/native-arrays/) | Each compiler rebuilt both Linux targets byte for byte, compared 36 array slots with equivalent records and verified 70 rejections. The [update suite](../bootstrap/tests/array-with/) checked all 36 positions and 54 rejections. | Each ran three array programs and nine update programs in ordinary, strict and reachable builds. The [strict borrow tests](../bootstrap/tests/borrow-conflicts/) covered all 120 parameter pairs, 11 accepted cases and 22 strict rejections on each compiler. |
| [Windows x64](../bootstrap/targets/windows/verify.sh) | Both Linux generators verified 323 PE images and 259 source rejections. The verifier rejected 2,775 damaged images without executing them. | Windows x64 build 10.0.26200.9974 passed 293 bundled cases, including empty and spaced arguments. Two successive [PE compiler](../bootstrap/targets/windows/README.md#rebuild-the-generator) rebuilds matched the original. The third stage reproduced `oil-linux.exe`, which rebuilt both Linux seeds byte for byte. |
| [macOS ARM64](../bootstrap/targets/macos/verify.sh) | Both Linux generators reproduced the signed seed and checked 127 Darwin programs each. The Linux ARM64 harness passed 16 scripted file I/O cases. | Apple silicon on macOS 27.3 passed 130 signature checks and 167 runs (six samples and 161 replays). Two native compiler rebuilds matched the seed. The Mac compiler reproduced both Linux seeds and [five native tools](../bootstrap/targets/macos/tests/tools/). All 35 tool comparisons with Linux passed. |
| [macOS x64](../bootstrap/targets/macos-x64/verify.sh) | Verified 139 signed Mach-O images and 726 rejections. The [Linux harness](../bootstrap/targets/macos-x64/linux_harness.py) passed 233 runs with adapted system calls. Two compiler rebuilds and both Linux seeds matched byte for byte. | In an earlier test on Apple silicon, all six samples passed `lipo -archs` and `codesign --verify --strict`. Launching `hello` failed with `Bad CPU type in executable`. Execution on Intel hardware and under translation remains unverified. |
| [Wasm](../bootstrap/targets/wasm/verify.sh) | Verified 678 modules, 4,692 rejections and capacity boundaries with both generators. | The [in-memory compiler](../bootstrap/examples/wasm-compiler/) rebuilt itself twice byte for byte in Node. Six programs matched both Linux-hosted Wasm generators for module bytes and both native Oil backends for stdout. |

## Fixed arrays and strict borrows

On Apple silicon, [copy.oil](../bootstrap/tests/array-with/copy.oil)
printed all 16 expected lines. It checks that `array_with` evaluates
the original array before the replacement and leaves the original and
its aliases unchanged. The earlier run with the `873b4686` seeds checked
the ten lines from [window.oil](../bootstrap/tests/native-arrays/window.oil).
With `--strict-borrows`, both Apple silicon runs rejected
[`aliased_params(shared, shared)`](../bootstrap/tests/loan-views/fail/aliased_params.oil#L20)
at line 20, column 5 with `arguments alias during a borrow`. The helper
borrows one slice while writing through the other.

The [PE generator](../bootstrap/targets/windows/README.md#fixed-arrays)
and [both Wasm modes](../bootstrap/targets/wasm/README.md#fixed-arrays)
checked literals and constant reads at all 36 positions across lengths
one through eight. The PE suite also checked the 128-word staging limit.
The generators also checked all 36 constant-index updates. The PE
checker compared all 36 checked reads, 28 checked updates and 75 misses
against [oarray](../bootstrap/tools/oarray/). On Windows the third stage verified 203
array rejections alongside 15 private function and 158 unsigned arithmetic
rejections. The [Linux and Wasm checks](../bootstrap/tests/array-cross/)
matched all 48 images across hosts, including effectful computed updates.

## Windows diagnostics

Use the [download manifest](https://nearbycoder.github.io/oil/install.json)
to select a native binary and verify the published length and SHA-256.
All four downloads accept `check --json`. The Windows PE compiler reports
the first error. The [diagnostic matrix](../bootstrap/tests/pe-json/)
compared six successes and 52 rejections. Linux and the PE generator
agreed on acceptance in every case. The first-error location differed in
17 cases, so use the compiler for the target being edited.

On native Windows, all 57 portable JSON reports matched the Linux-hosted
PE generator byte for byte, including paths with Unicode characters.
The [replay](../bootstrap/tests/pe-json/#replay-on-windows-x64) checked
51 rejections and compared executable bytes for the six successes.
The remaining case uses a Unix-only filename.

## Portable suite

The [portable suite](../bootstrap/tests/portable/) at `8764281d` includes
[checked reads](../bootstrap/tests/portable/indexed.oil),
[checked updates](../bootstrap/tests/portable/checked-update.oil) and
[generic option fields](../bootstrap/tests/portable/generic-option.oil). Every host
must preserve element evaluation order, distinguish the largest unsigned
value from a miss at that index and avoid evaluating the second lookup
when the first fails. Counts are per runner.

| Target | Runner | Programs executed | Expected rejections |
| --- | --- | ---: | ---: |
| Linux x64 | Native | 30 | 135 |
| Linux ARM64 | QEMU | 30 | 135 |
| macOS ARM64 | Linux syscall adapter under QEMU | 30 | 135 |
| macOS ARM64 | Apple silicon | 30 | 135 |
| Windows x64 | Wine | 26 | 122 |
| Windows x64 | Native | 26 | 122 |
| Wasm standalone | Node | 27 | 122 |
| Wasm runtime | Node | 27 | 122 |

Linux and Apple silicon run four [additional programs](../bootstrap/tests/portable/#seed-specific-cases).
Both Wasm modes accept a [call with two eight-word records and a boolean](../bootstrap/tests/portable/record-option-arguments.oil).
Wasm counts source parameters separately from live words. The other
backends reject this call at their 16-word limit. Both Wasm modes at
`41745dff` passed the [shared strict divisor test](../bootstrap/tests/ordered-cross/).

The [generic record suite](../bootstrap/tests/generic-cross/) compared
four generic programs with four concrete versions on each of six targets.
All 24 pairs matched byte for byte within their target. All 48 executions
matched the expected output. The same 13 invalid substitutions failed on
each target with the expected message and byte location. This comparison
used Node, Wine and the Darwin adapter alongside both Linux targets.
The portable suite above also exercised the reading example on hardware.

## Optional results and helper writes

The [optional result suite](../bootstrap/tests/result-option-cross/)
ran eight direct programs and eight record equivalents on each of six
runners. All 96 traces matched, including an absent value, a present zero
and an error carrying the largest unsigned index. The suite checked 263
rejected builds. Both Wasm modes emitted identical modules for each pair.

The [option array suite](../bootstrap/tests/option-array-cross/) ran 36
lowered controls and 57 direct programs. It checked 682 rejected builds
and 87 additional lowerer errors. Linux x64 ran natively, Linux ARM64
under QEMU, Darwin under the Linux ARM64 adapter, PE in Wine and both
Wasm modes in Node. On hardware, Windows ran 12 option array programs
and checked 111 diagnostics with its third compiler stage. The Mac ran
ten programs covering 30 slots and checked 157 rejections.

The [ownership](../bootstrap/tests/ownership-probes/),
[helper](../bootstrap/tests/helper-chains/) and
[capture](../bootstrap/tests/capture-edge/) tests agreed on all 277
programs on Linux x64, emulated Linux ARM64 and Apple silicon.
Compared with `335f9f8e`, 14 more ordinary mutations now fail strict
checking. Both Linux targets retained identical ordinary executables
and maps. See the [remaining limits](language-gaps.md#array-and-loan-checks-outside-the-123-probes).

On Windows hardware the third compiler stage rechecked 39 option result
diagnostics and 112 generic record diagnostics alongside the array tests.
On Apple silicon the [native option suite](../bootstrap/tests/result-options/)
passed seven programs and 77 rejections. The [helper example](../bootstrap/tests/helper-loans/relay.oil)
printed 65 and 66 in ordinary mode. With `--strict-borrows` the Mac
compiler rejected the call at byte 507 and wrote no executable. PE and
Wasm do not offer this strict mode.

## Other coverage

The [Crude gallery](../bootstrap/tests/gallery/) at `4f0e1e31` compared
Oil `08aa53d3` with Crude's locked Oil revision `bdf6d0c0`. The original
and edited reference builds each passed checks for 80 Wasm demos,
200 walkthroughs and 104,393,728 native pixels. Linux x64, Linux ARM64
under QEMU and Wasm in Node each matched 1,545 trees and 463,256,064
pixels at setup and after each of 1,259 events. The
test covered 77 scene replays, 200 walkthroughs, five focused cases
and four edited replays. It used headless software rendering. Browser
and GPU behavior remain outside this test.

Both Darwin emitters now check capacity before appending instructions.
Native Apple silicon tests rejected oversized output and a function
split across an import boundary without creating an executable.
The [workspace checks](../bootstrap/tests/layout/) cover compiler scratch
areas and adapter storage. The portable cases include signed division
and remainder, sign guards on record fields and final wildcards.

The [project suite](../bootstrap/targets/macos/tests/projects/) ran five
locked applications on Apple silicon at `f62e9904`. These include the
[tiles example](../bootstrap/examples/tiles/) with two private functions
named `edge`. The suite compared twelve signed binaries
with Linux cross-builds and verified a stale snapshot, focused cache
recovery and the machine-readable agent responses. A macOS Bash 3.2
failure in focused tests was fixed in `dffaae7`.

[Independent diagnostics](../bootstrap/tests/multi/) passed on Linux x64,
emulated Linux ARM64 and native Apple silicon. Run
`python3 bootstrap/tests/multi/verify.py` on each host. For recoverable
errors, `check --json --all` reports at most one per function, up to 32
overall. Imports can lower that limit. Ordinary checks still stop at the
first error.

Both Wasm modes support [nominal enums](../bootstrap/targets/wasm/README.md#enums),
record and enum payloads in private typed results, and
[typed recovery](../bootstrap/targets/wasm/verify-enums.mjs). Exported
result signatures still require the numeric pair. The compiler module
uses runtime mode with one bundled input and no imports.

## Remaining dependencies and acceptance tests

| Milestone | Current boundary | Next check |
| --- | --- | --- |
| Windows x64 on Windows | The [native runner](../bootstrap/targets/windows/verify-ssh.py) checks compiler rebuilds, the command bundle, portable cases and JSON diagnostics with Unicode paths. | Extend hardware coverage to the remaining Wine tests for Unicode and long arguments, file operations and device errors. |
| Windows shared frontend | The PE generator builds `oil-linux.exe` from `bootstrap/oil.oil`. That program accepts the full Linux language and emits ELF files. The separate `oil-pe.exe` emits PE files from a smaller subset. | Connect the full checker to PE output. Verify paths and filesystem behavior on Windows, including reparse points and imports. |
| macOS x64 execution | The [cross-compiler](../bootstrap/targets/macos-x64/) emits thin x86_64 images. The Linux harness substitutes Darwin system calls. | Run `bootstrap/targets/macos-x64/verify.sh --bundle NEW_DIRECTORY` on Linux. Run `sh verify-macos.sh` inside the bundle on an Intel Mac. Record translated execution separately. |
| macOS x64 self-build | The [runtime](../bootstrap/targets/macos-x64/runtime.oil) supports self-compilation with the Linux syscall adapter. | Set `OIL_SEED` to a trusted Intel Mac compiler. Rebuild the tools and compiler twice on macOS x64, compare bytes, then run the I/O, import and diagnostic suites. |
| Wasm file driver | The module replaces the native file CLI. The [checker](../bootstrap/targets/wasm/compile.oil) accepts only `native` and `stdout` effects. The full Linux compiler also exceeds the [64 KiB literal limit](../bootstrap/targets/wasm/capacity.md). | Define host handling for arguments, input and file creation. Test multi-file locations, exact-fit and oversized literals, and output refusal on errors. |

## Reproduce the cross-builds

Run in Bash from the repository root on Linux x64 with Python 3 and Node.
At `8764281d`, both Linux generators produced identical bytes for each
Windows x64 executable.

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `oil-pe.exe` | 257,024 | `acd29bc5aec8d94469402ec9b546fef952d68b3fae45fc07e0b2865be97e208d` |
| `oil-linux.exe` | 521,728 | `ff3b416d06fed1c16667b0784daf7203a4c030e7be98c586dcb80004c7f3a51b` |

The final comparison runs a [typed enum example](../bootstrap/tests/variants/pass/typed.oil)
compiled by the Wasm module and compares stdout with Linux Oil.

```bash
set -euo pipefail
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
cd bootstrap
sha256sum -c SHA256SUMS
seed=./seeds/oil-linux-x64
pe=(targets/windows/{source,expressions,statements,pe,x64,main}.oil)
"$seed" build "${pe[@]}" -o "$d/pe"
"$d/pe" check "${pe[@]}"
"$d/pe" build "${pe[@]}" -o "$d/oil-pe.exe"
"$d/pe" build oil.oil -o "$d/oil-linux.exe"
sha256sum "$d/oil-pe.exe" "$d/oil-linux.exe"
targets/macos-x64/rebuild.sh "$d/mac"
intel="$d/mac/oil-macos-x64"
"$intel" build targets/macos-x64/hello.oil -o "$d/hello"
python3 -B targets/macos-x64/inspect_image.py "$d/hello"
examples/wasm-compiler/build.sh "$d/wasm"
src=tests/variants/pass/typed.oil
"$d/wasm/oil-wasm" --runtime "$src" -o "$d/typed.wasm"
node examples/wasm-compiler/cli.mjs "$d/wasm/compiler.wasm" "$src" -o "$d/rebuilt.wasm"
cmp "$d/typed.wasm" "$d/rebuilt.wasm"
"$seed" build "$src" -o "$d/native"
"$d/native" > "$d/expected"
node tests/portable/run.mjs "$d/rebuilt.wasm" | cmp "$d/expected" -
```
