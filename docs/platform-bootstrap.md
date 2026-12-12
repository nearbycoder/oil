# Platform bootstrap checks

These checks used the `90b6e9ec` bootstrap. The Windows stage ran
at that revision. Apple silicon and the portable corpus ran at
`9081eeba`, and Intel Mac cross-tests ran at `f1efc604`. The full Wasm
suite below is from `2a70eef4`. The [Linux driver](../bootstrap/oil.oil)
accepts `linux-x64` and `linux-arm64` after `--target`. The other targets
use separate drivers. A self-build below means that a generated compiler
ran and rebuilt its own Oil sources.

## Verified scope

The cross-builds used Linux x64 and Linux ARM64 under QEMU. Set
`QEMU_AARCH64` to the emulator path on Linux x64 to repeat both sides.
The linked scripts also report skipped runners.

| Target | Generator checks | Execution and rebuilds |
| --- | --- | --- |
| [Windows x64](../bootstrap/targets/windows/verify.sh) | Verified 224 PE images and 257 source rejections. Rejected 2,346 damaged images without executing them. | Under Wine, two successive rebuilds of the [six-source PE compiler](../bootstrap/targets/windows/README.md#rebuild-the-generator) matched the Linux-produced PE byte for byte. Wine also passed 194 bundled cases and ran a Windows build of the unmodified Linux compiler that reproduced both Linux seeds, a program and its map. Native Windows remains unverified. |
| [macOS ARM64](../bootstrap/targets/macos/verify.sh) | Both Linux generators reproduced the signed seed and checked 123 Darwin programs each. The Linux ARM64 harness passed 16 scripted file I/O cases. | Apple silicon on macOS 27.3 passed 128 signature checks and 164 sample and replay runs. Two native compiler rebuilds matched the seed. The Mac compiler also reproduced both Linux seeds and five native tools. |
| [macOS x64](../bootstrap/targets/macos-x64/verify.sh) | Verified 81 signed Mach-O images and 374 rejections. The [Linux harness](../bootstrap/targets/macos-x64/linux_harness.py) passed 179 runs with adapted system calls. Two compiler rebuilds and both Linux seeds matched byte for byte. | In an earlier test on Apple silicon, all six samples passed `lipo -archs` and `codesign --verify --strict`. Launching `hello` failed with `Bad CPU type in executable`. Execution on Intel hardware and under translation remains unverified. |
| [Wasm](../bootstrap/targets/wasm/verify.sh) | Verified 388 modules, 2,473 rejections and capacity boundaries with both generators. | The [in-memory compiler](../bootstrap/examples/wasm-compiler/) rebuilt itself twice byte for byte in Node. Six programs matched both Linux-hosted Wasm generators for module bytes and both native Oil backends for stdout. |

The [portable suite](../bootstrap/tests/portable/) ran 26 programs and
checked 114 rejections on each Linux CPU and on Apple silicon. Windows under
Wine and both Wasm modes each ran 20 programs and checked 89 rejections.

Both Darwin emitters now check capacity before appending instructions.
Native Apple silicon tests rejected oversized output and a function
split across an import boundary without creating an executable.
The [workspace checks](../bootstrap/tests/layout/) cover compiler scratch
areas and adapter storage. The portable cases include signed division
and remainder, sign guards on record fields and final wildcards.

The [project suite](../bootstrap/targets/macos/tests/projects/) ran four
locked applications on Apple silicon. It compared eleven signed binaries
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
| Windows x64 on Windows | Wine exercised Win32 file I/O, snapshots, diagnostics and exclusive creation. | Generate the [Windows bundle](../bootstrap/targets/windows/README.md#tests) with `bootstrap/targets/windows/verify.sh --bundle NEW_DIRECTORY`. Run `verify.cmd` on Windows x64 to compare both compiler rebuilds, application bytes, stdout and status. |
| Windows shared frontend | The PE generator builds `oil-linux.exe` from `bootstrap/oil.oil`. That program accepts the full Linux language and emits ELF files. The separate `oil-pe.exe` emits PE files from a smaller subset. | Connect the full checker to PE output. Verify paths and filesystem behavior on Windows, including reparse points and imports. |
| macOS x64 execution | The [cross-compiler](../bootstrap/targets/macos-x64/) emits thin x86_64 images. The Linux harness substitutes Darwin system calls. | Run `bootstrap/targets/macos-x64/verify.sh --bundle NEW_DIRECTORY` on Linux. Run `sh verify-macos.sh` inside the bundle on an Intel Mac. Record translated execution separately. |
| macOS x64 self-build | The [runtime](../bootstrap/targets/macos-x64/runtime.oil) supports self-compilation with the Linux syscall adapter. | Set `OIL_SEED` to a trusted Intel Mac compiler. Rebuild the tools and compiler twice on macOS x64, compare bytes, then run the I/O, import and diagnostic suites. |
| Wasm file driver | The module replaces the native file CLI. The [checker](../bootstrap/targets/wasm/compile.oil) accepts only `native` and `stdout` effects. The full Linux compiler also exceeds the [64 KiB literal limit](../bootstrap/targets/wasm/capacity.md). | Define host handling for arguments, input and file creation. Test multi-file locations, exact-fit and oversized literals, and output refusal on errors. |

## Reproduce the cross-builds

Run in Bash from the repository root on Linux x64 with Python 3 and Node.
At `90b6e9ec`, `oil-pe.exe` has SHA-256
`9f152eebfbc6b820862ba279cfba74ef1c66a066285d0f2355eba7962483d3d5`.
The Windows-hosted `oil-linux.exe` has SHA-256
`e1d2199e251670a81a24d9bb30e149d2d5fa0f4d425394ed257648f128bc8fc1`.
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
