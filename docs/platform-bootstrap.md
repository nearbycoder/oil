# Platform bootstrap checks

Self-hosting requires a compiler running on the target to rebuild its own
source. Record the compiler sources, host, output format and runner separately.
The [Linux driver](../bootstrap/oil.oil) accepts only `linux-x64` and
`linux-arm64` after `--target`. The other generators have separate drivers.

## Measured baseline

Local run with the targets and seeds at `9829792df6ab`, Linux x64, emulated
Linux ARM64, Python 3 and Node 26.11.1. All three seed hashes matched.
Run the linked scripts from the repository root with `QEMU_AARCH64` set
to the emulator path to include the second CPU.

| Generator | Passed locally | Execution coverage |
| --- | --- | --- |
| [Windows x64](../bootstrap/targets/windows/verify.sh) | Inspected 143 PE images, rejected 215 inputs and 1,378 damaged images | No Wine or Windows execution in this run |
| [macOS ARM64](../bootstrap/targets/macos/verify.sh) | Reproduced the signed seed byte for byte and checked 121 Darwin programs plus diagnostics on each Linux CPU | 16 scripted file I/O cases under emulation. [Native evidence](../bootstrap/targets/macos/README.md#native-apple-silicon-verification) covers Apple silicon |
| [Wasm](../bootstrap/targets/wasm/verify.sh) | Verified 195 modules, 750 rejections and capacity boundaries with both generators | The [portable suite](../bootstrap/tests/portable/verify.py) ran 8 programs in Node and checked 19 compiler rejections per mode |

## Dependencies and acceptance

The [in-memory Wasm example](../bootstrap/examples/wasm-compiler/) rebuilt
its compiler module twice byte for byte in Node. Six application modules
matched the Linux-hosted Wasm generators on x64 and emulated ARM64. Their
stdout matched the corresponding native programs. Run
`bootstrap/examples/wasm-compiler/verify.sh` to repeat this test.

The rows below describe further work.

| Milestone | Dependency | Acceptance test |
| --- | --- | --- |
| Windows x64 execution | Build the [Windows bundle](../bootstrap/targets/windows/README.md#tests) with `bootstrap/targets/windows/verify.sh --bundle NEW_DIRECTORY`. | Run `verify.cmd` on Windows x64. Check byte-exact stdout and exit codes, including quoted arguments. Record OS version and test Unicode paths separately. |
| Windows x64 subset compiler | Add `fs` to [effect checking](../bootstrap/targets/windows/source.oil), then implement `file_read`, `redirect`, `bytes_from_cells` and `fault` in the [emitter](../bootstrap/targets/windows/x64.oil). Extend [PE imports](../bootstrap/targets/windows/pe.oil) and unwind data. Route writes through the redirected handle. | Exercise UTF-8 paths, exact-fit and oversized reads, missing files, stderr and existing destinations. Cross-build the six original sources below to PE. On Windows rebuild twice, compare all three executables with `fc /b`, then compile and run the bundle fixtures. Require only OS libraries at run time. |
| Windows shared frontend | Reuse the declaration selection in [prepare.oil](../bootstrap/targets/macos/prepare.oil). Adapt the shared x64 calling convention at Win32 API boundaries. Provide `bytes_to_cells`, `redirect_input`, `file_info` and `is_arm64`. Handle both path separators in `load_imports`. | Test sibling imports, rejected links, multi-file diagnostics, exclusive creation and the [portable corpus](../bootstrap/tests/portable/). Repeat the native rebuild with this compiler's source. Compiling the Linux driver alone produces an ELF generator. |
| macOS x64 image | [macho.oil](../bootstrap/targets/macos/macho.oil) sets cell 2 to ARM64 and copies four-byte instructions. Select the shared x64 emitter, copy exact byte lengths and replace ARM64 ADR patches for literals and workspace with x64 RIP-relative references. Parameterize [CPU fields, alignment and signing identity](../bootstrap/targets/macos/image.oil). | Extend [independent validation](../bootstrap/targets/macos/verify.py) for x86_64, odd code lengths, segment bounds, entry, UUID and page hashes. Reject damaged images. Keep the ARM64 seed byte-identical. |
| macOS x64 compiler | Port [Darwin startup and builtins](../bootstrap/targets/macos/runtime.oil), including argv, file metadata, redirection, faults and packed I/O. The [rebuild script](../bootstrap/targets/macos/rebuild.sh) and [native suite](../bootstrap/targets/macos/verify-selfhost.sh) currently select Apple silicon on Darwin. | Run `codesign --verify --strict` on original images. On an Intel Mac, rebuild the preparation tool and compiler twice from source, compare bytes and run the I/O and import tests. Report translation runs separately. |
| Wasm CLI and shared frontend | The module replaces the file driver. The [Wasm checker](../bootstrap/targets/wasm/compile.oil) accepts only `native` and `stdout`. The [64 KiB literal limit](../bootstrap/targets/wasm/capacity.md) blocks the full Linux compiler in runtime mode. | Define a host interface for files, arguments and diagnostics. Check both sides of the literal limit and require byte-identical output for the chosen compiler source. |

## Reproduce the compiler boundaries

Use Bash from the repository root on Linux x64. The following probes expect
status 2 and no output file on rejection. The PE diagnostic `native` points
at `fs` because the effects parser tries `native` last.

```bash
set -eu
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
cd bootstrap
sha256sum -c SHA256SUMS
seed=./seeds/oil-linux-x64
pe=(targets/windows/{source,expressions,statements,pe,x64,main}.oil)
wasm=(targets/wasm/{source,binary,compile}.oil)
"$seed" build "${pe[@]}" -o "$d/pe"
"$seed" build "${wasm[@]}" -o "$d/wasm"
reject() {
    if "$@" -o "$d/rejected"; then return 1; else test "$?" = 2; fi
    test ! -e "$d/rejected"
}
reject "$d/pe" build "${pe[@]}"       # main.oil:7:53, fs
reject "$d/wasm" --runtime "${wasm[@]}" # unsupported effect
reject "$d/wasm" oil.oil              # source too large
reject "$d/wasm" --runtime oil.oil    # literal pool too large
```

The six PE sources fit through the checker and image layout with four
inert stand-ins and `fs` removed in a temporary copy. This isolates the next
runtime work. The stand-ins cannot read files, report errors or rebuild Oil.
Continue in the same shell.

```bash
sed 's/, fs//g' "${pe[@]}" > "$d/probe.oil"
cat >> "$d/probe.oil" <<'OIL'
fn fault(msg: bytes, code: u64) -> u64 needs { native } { 1 }
fn bytes_from_cells(a: u64, b: u64) -> bytes needs { native } { "" }
fn file_read(path: bytes, a: u64, b: u64) -> result needs { native } { err(2) }
fn redirect(path: bytes, mode: u64) -> u64 needs { native } { 0 }
OIL
"$d/pe" check "$d/probe.oil"
```
