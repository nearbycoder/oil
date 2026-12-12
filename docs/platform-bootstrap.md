# Platform bootstrap checks

The Windows, Apple silicon and portable checks used the compiler
and seeds at `8c1557bd`. The Intel Mac row retains its `480db0b7`
baseline. The Linux host generated executables for both Linux targets,
Windows, macOS ARM64 and Wasm. We also checked the Windows and Apple
silicon builds on their native hosts.
The [Linux driver](../bootstrap/oil.oil)
accepts `linux-x64` and `linux-arm64` after `--target`. The other targets
use separate drivers. A self-build below means that a generated compiler
ran and rebuilt its own Oil sources.

## Verified scope

The cross-builds used Linux x64 and Linux ARM64 under QEMU. Set
`QEMU_AARCH64` to the emulator path on Linux x64 to repeat both sides.
The linked scripts also report skipped runners.

| Target | Generator checks | Execution and rebuilds |
| --- | --- | --- |
| [Windows x64](../bootstrap/targets/windows/verify.sh) | Verified 254 PE images and 259 source rejections. Rejected 2,502 damaged images without executing them. | Windows x64 build 10.0.26200.9974 passed 224 bundled cases, including empty and spaced arguments. Two successive [PE compiler](../bootstrap/targets/windows/README.md#rebuild-the-generator) rebuilds matched the original. The third stage reproduced `oil-linux.exe`, which rebuilt both Linux seeds byte for byte. |
| [macOS ARM64](../bootstrap/targets/macos/verify.sh) | Both Linux generators reproduced the signed seed and checked 124 Darwin programs each. The Linux ARM64 harness passed 16 scripted file I/O cases. | Apple silicon on macOS 27.3 passed 129 signature checks and 165 sample and replay runs. Two native compiler rebuilds matched the seed. The Mac compiler also reproduced both Linux seeds and five native tools. |
| [macOS x64](../bootstrap/targets/macos-x64/verify.sh) | Verified 132 signed Mach-O images and 714 rejections. The [Linux harness](../bootstrap/targets/macos-x64/linux_harness.py) passed 228 runs with adapted system calls. Two compiler rebuilds and both Linux seeds matched byte for byte. | In an earlier test on Apple silicon, all six samples passed `lipo -archs` and `codesign --verify --strict`. Launching `hello` failed with `Bad CPU type in executable`. Execution on Intel hardware and under translation remains unverified. |
| [Wasm](../bootstrap/targets/wasm/verify.sh) | Verified 510 modules, 3,753 rejections and capacity boundaries with both generators. | The [in-memory compiler](../bootstrap/examples/wasm-compiler/) rebuilt itself twice byte for byte in Node. Six programs matched both Linux-hosted Wasm generators for module bytes and both native Oil backends for stdout. |

Use the [download manifest](https://nearbycoder.github.io/oil/install.json)
to select a native binary and verify the published length and SHA-256.
All four downloads accept `check --json`. The Windows PE compiler reports
the first error. The [diagnostic matrix](../bootstrap/tests/pe-json/)
compared six successes and 52 rejections. Linux and the PE generator
agreed on acceptance in every case. The first-error location differed in
17 cases, so use the compiler for the target being edited.
On native Windows, all 57 portable JSON reports matched the Linux-hosted
PE generator byte for byte, including Unicode paths and 51 errors.
The other filename is specific to Unix. The two Wasm modes at
`41745dff` passed the [shared strict divisor test](../bootstrap/tests/ordered-cross/).

The [portable suite](../bootstrap/tests/portable/) ran 27 programs and
checked 123 rejections on each Linux CPU and on Apple silicon.
Windows x64 ran 23 programs and rejected 110, on hardware and under
Wine. Each Wasm mode ran 24 programs and rejected 110. The difference
is intentional. A call with two eight-word records and one boolean
runs on Wasm, which counts source parameters separately from live
words. The other backends reject this call at their 16-word limit.

Both Darwin emitters now check capacity before appending instructions.
Native Apple silicon tests rejected oversized output and a function
split across an import boundary without creating an executable.
The [workspace checks](../bootstrap/tests/layout/) cover compiler scratch
areas and adapter storage. The portable cases include signed division
and remainder, sign guards on record fields and final wildcards.

The [project suite](../bootstrap/targets/macos/tests/projects/) ran five
locked applications on Apple silicon at `6c118c2a`. These include the new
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
| Windows x64 on Windows | The [native runner](../bootstrap/targets/windows/verify-ssh.py) checks compiler rebuilds, the command bundle and portable cases. | Extend hardware coverage to the Wine-only Unicode path, long argument and error handling tests. |
| Windows shared frontend | The PE generator builds `oil-linux.exe` from `bootstrap/oil.oil`. That program accepts the full Linux language and emits ELF files. The separate `oil-pe.exe` emits PE files from a smaller subset. | Connect the full checker to PE output. Verify paths and filesystem behavior on Windows, including reparse points and imports. |
| macOS x64 execution | The [cross-compiler](../bootstrap/targets/macos-x64/) emits thin x86_64 images. The Linux harness substitutes Darwin system calls. | Run `bootstrap/targets/macos-x64/verify.sh --bundle NEW_DIRECTORY` on Linux. Run `sh verify-macos.sh` inside the bundle on an Intel Mac. Record translated execution separately. |
| macOS x64 self-build | The [runtime](../bootstrap/targets/macos-x64/runtime.oil) supports self-compilation with the Linux syscall adapter. | Set `OIL_SEED` to a trusted Intel Mac compiler. Rebuild the tools and compiler twice on macOS x64, compare bytes, then run the I/O, import and diagnostic suites. |
| Wasm file driver | The module replaces the native file CLI. The [checker](../bootstrap/targets/wasm/compile.oil) accepts only `native` and `stdout` effects. The full Linux compiler also exceeds the [64 KiB literal limit](../bootstrap/targets/wasm/capacity.md). | Define host handling for arguments, input and file creation. Test multi-file locations, exact-fit and oversized literals, and output refusal on errors. |

## Reproduce the cross-builds

Run in Bash from the repository root on Linux x64 with Python 3 and Node.
At `8c1557bd`, `oil-pe.exe` has SHA-256
`e89fdbc636cdaab3c2071ccc6c1c8bbfb34709abb52a6a8e8ce7506d44f604c9`.
The Windows-hosted `oil-linux.exe` has SHA-256
`a1b55a6a53ead7023461150bee9e2262e9fe535be79c519054e6522dea6d35ba`.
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
