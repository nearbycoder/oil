# Rebuild the Oil Wasm compiler in WebAssembly

The compiler module accepts Oil source bytes and returns a Wasm module.
Its only exports are `memory` and `main`. It has no imports. The same module
can compile its own source, including its parser, checker and binary writer.

## Try it

From the repository root, use Node.js 20+ and a trusted [Oil seed](../../README.md#verification-and-provenance).
The build script selects Linux x64, Linux ARM64 or Apple silicon. Set
`OIL_SEED` to use another compatible native compiler.

```sh
set -eu
example=bootstrap/examples/wasm-compiler
tmp=$(mktemp -d)
build="$tmp/build"
"$example/build.sh" "$build"
node "$example/cli.mjs" "$build/compiler.wasm" "$build/compiler.oil" -o "$tmp/first.wasm"
node "$example/cli.mjs" "$tmp/first.wasm" "$build/compiler.oil" -o "$tmp/second.wasm"
cmp "$build/compiler.wasm" "$tmp/first.wasm"
cmp "$tmp/first.wasm" "$tmp/second.wasm"
node "$example/cli.mjs" "$tmp/second.wasm" bootstrap/tests/portable/records.oil -o "$tmp/records.wasm"
node bootstrap/tests/portable/run.mjs "$tmp/records.wasm"
```

Both comparisons should be silent. The last command prints
`swapped 9 42` and `original 42 9` on separate lines.
The CLI requires a new output path. On rejection it prints the message
and zero-based byte offset to stderr and exits 2 before creating output.

[build.sh](build.sh) uses the seed to build the [native Wasm generator](../../targets/wasm/).
[prepare.mjs](prepare.mjs) copies declarations from the generator, replacing
its file loader, CLI, diagnostics and stream writer with [entry.oil](entry.oil).
The native generator compiles this bundle once with `--runtime`. Each
subsequent build needs only the Wasm compiler, input bytes and a Wasm host.
The [Linux ELF compiler](../../oil.oil) has a different frontend and driver.

## Host interface

[host.mjs](host.mjs) works in a browser or Node. Call
`compile(compiler, source)` with a trusted `WebAssembly.Module` and a
`Uint8Array`. The result is a validated `Uint8Array`. Source diagnostics
throw `SyntaxError` with an `offset` property. Oversized inputs throw
`RangeError`. Unexpected traps propagate to the caller.

Reuse the compiled module. Instantiate it **once per input**. The compiler
assumes zeroed scratch memory. Workspace cell `i` is a little-endian u64
at byte `131072 + 8 * i` in exported memory. Each byte of an input,
output or message occupies the low byte of a separate cell.

| When | Cells | Meaning |
| --- | --- | --- |
| Before `main()` | 0, then 10000 onward | Source length, then that many bytes. Leave every other workspace cell zero. |
| Normal return | 101, then 2000000 onward | Output length, then the Wasm bytes. Copy them before releasing the instance. |
| Compiler rejection | 102, 103, then 128 onward | Message length, source byte offset, then up to 256 message bytes. Read these after the trap. Ignore output storage. |
| Other trap | 102 is zero | Discard the instance and propagate the failure. |

The module always uses [runtime mode](../../targets/wasm/README.md#runtime-checks-and-crude-integration).
Supply one bundled source without NULs. The limits include 262,144 source
bytes, 65,536 decoded literal bytes, 1,024 functions and 1,000,000 output
bytes. See [capacity](../../targets/wasm/capacity.md) for other constraints.
Programs using output may import `oil.emit_byte` even though the compiler
itself has no imports.

Run this example with trusted inputs. A fresh instance isolates state
between compilations. It imposes no time limit. The synchronous host can
block, and validation alone says nothing about program behavior. For
untrusted input, run compilation and execution separately in disposable
workers or processes with external resource limits and restricted imports.

## Verification

Run `bootstrap/examples/wasm-compiler/verify.sh` from the repository root.
An optional argument selects a directory of seeds. On Linux set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an emulator path to
exercise both CPU targets. A missing emulator produces an explicit skip.

The [tests](verify.mjs) compare both rebuilds with the original module.
For six programs they compare the emitted bytes to the native Wasm
generator and the running program's stdout to native Oil, including NUL
and 255. They also check diagnostic text and offsets, exact-fit and
oversized inputs, invalid cells, isolation after a trap, and CLI output
creation. Linux x64 and emulated Linux ARM64 passed locally with Node 26.11.1.
