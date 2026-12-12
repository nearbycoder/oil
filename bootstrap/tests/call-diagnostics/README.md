# Detailed call diagnostics

On Linux or Apple silicon, run `oil check --json --detail app.oil`.
The flag pair can also follow the last path. The checker keeps the
`oil.check.v1` envelope, first-error behavior and exit status. Plain
`check`, `build` and `check --json` keep their existing call diagnostics.

For ordinary calls, `callee` names the function and `argumentIndex` starts
at zero. File-local `byte` and exclusive `endByte` count UTF-8 bytes.

| Code | Span | Repair context |
| --- | --- | --- |
| `call.missing` | Empty span before `)` | `expectedCount`, `actualCount`, `expectedType` of the first missing parameter |
| `call.excess` | First extra expression, excluding commas | `expectedCount`, `actualCount` |
| `call.type` | Mismatched expression | `expectedType`, `actualType` |

For example, given `fn limit(n:u64,flag:bool)->u64{n}`, the call
`limit(5,"yes")` reports `call.type` for parameter `flag` at index 1.
The span includes both quotes. Replacing it with `true` makes the call valid.

For source functions, `parameter` names the affected parameter when one
exists. The optional `declaration` locates that name, or the function name
for an excess argument. Builtins have no source declaration. If one
expression spans separate inputs, use `combinedByte` and `combinedEndByte`.
There is no file-local `endByte` in that case. The checker does not suggest
values, remove separators or apply edits. Specialized errors such as
constructor, effect and range failures keep their existing messages.

Run `python3 bootstrap/tests/call-diagnostics/verify.py` to test temporary
compiler builds on Linux or the checked-in seed on Apple silicon. Alternatively, pass a directory containing staged
`oil-linux-x64` and `oil-linux-arm64` binaries. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to test the other compiler too.
