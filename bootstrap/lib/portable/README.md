# Portable Oil library

Use these source files on Linux x64 and ARM64, Apple silicon, Windows
x64 and either Wasm mode. The [six-path gate](../../tests/portable-03/)
checks the shared subset with the v0.2.0 compilers and the checkout.
The typed map needs the checkout's array fields and wide results.

Start with [types.oil](types.oil). For the map, put [map.oil](map.oil)
next so its types precede every function. Add the modules you need,
then your caller, as separate files. This Bash example runs the
[migration](../../tests/portable-03/migrate.oil) from the repository root.

```bash
(
  set -eu
  case "$(uname -sm)" in
    "Linux x86_64") oil=bootstrap/seeds/oil-linux-x64 ;;
    "Linux aarch64") oil=bootstrap/seeds/oil-linux-arm64 ;;
    "Darwin arm64") oil=bootstrap/seeds/oil-macos-arm64 ;;
    *) exit 1 ;;
  esac
  work=$(mktemp -d)
  tests=bootstrap/tests/portable-03
  files=(bootstrap/lib/portable/{types,map,text,binary,collection,stream,time}.oil
         "$tests/migrate.oil")
  "$oil" check --json --must-use --strict-borrows "${files[@]}"
  "$oil" build --must-use --strict-borrows "${files[@]}" -o "$work/migrate"
  "$work/migrate" > "$work/actual"
  diff -u "$tests/migrate.out" "$work/actual"
)
```

## Choose an operation

| Module and running example | Contract |
| --- | --- |
| [Text](text.oil) · [example](../../tests/portable-03/text.oil) | `portable_starts_with` compares raw UTF-8 bytes. `portable_decimal` accepts one or more ASCII digits including leading zeros through the full unsigned 64-bit range. `Empty(0)`, `Digit(i)` and `Overflow(i)` locate the first error by zero-based byte offset. |
| [Binary](binary.oil) · [example](../../tests/portable-03/binary.oil) | `portable_write_u16be(view, at, n)` writes a big-endian word and returns the next offset. `portable_read_u16be(view, at)` returns its value. Both need `native`. Pass offsets relative to the slice. A write checks `Value(n)`, `Invalid(at)` and `Short(at)` before storing either byte. `Access(code)` preserves workspace errors. |
| [Collection](collection.oil) · [example](../../tests/portable-03/collection.oil) | `portable_slot(keys, values, key)` searches three unsigned keys and three optional unsigned values. It returns the first occupied match, otherwise the first vacancy. If full and missing, both fields are absent. An empty slot's key is ignored. |
| [Stream](stream.oil) · [example](../../tests/portable-03/stream.oil) | `portable_step(high, input)` decodes a big-endian word incrementally. Begin with `high = none`. Pass `ok(some(byte))`, `ok(none)` for EOF or `err(code)` for an I/O failure. On success carry `step.high`, consume `step.word` when present and stop at `step.eof`. |
| [Time](time.oil) · [example](../../tests/portable-03/time.oil) | `portable_elapsed(start, sample)` takes a monotonic sample as a numeric result. Keep the same epoch and unit. It returns the unsigned difference, `Reversed(now)` for a backward sample or `Clock(code)` on failure. |

Keep the stream's pending high byte across empty chunks. Signal EOF
only when the source has finished. EOF after one byte returns
`Truncated(high)`. On `Io(code)` or `InvalidByte(n)`, keep the same
pending state if retrying. The input adapter owns the retry policy.
Pass only initialized bytes to the binary reader. Views share the packed
workspace and still observe writes through aliases.

## Migrate a 0.2 collection

1. Keep [the old split inputs](../../tests/portable-03/collection.oil)
   while supporting 0.2. Its front ends reject array fields. Pass the
   same three keys and three optional values, in order, to `portable_slot`.
2. After upgrading all consumers, include [map.oil](map.oil) and
   [collection.oil](collection.oil). Construct
   `let table: PortableMap<u64> = PortableMap(keys: keys, values: values);`
   or start with `portable_empty()`. Keep occupied keys unique. The
   [migration example](../../tests/portable-03/migrate.oil) compares
   absence, a stored zero and a nonzero value before updating a copy.
3. Use `portable_get(table, key)` for an optional value. Pass
   `some(n)` to `portable_set(table, key, value)` to insert or replace,
   and `none` to remove. Removing a missing key succeeds. Match both
   arms of `result<PortableMap<u64>, PortableMapError>`. Adopt the
   returned copy on success. A fourth distinct key returns `Full(key)`.
   `Index(i)` preserves a rejected array update. The original remains
   available on either path.

The map occupies nine logical words, three keys and three tag/payload
pairs. A result adds a tag. Use concrete `PortableMap<u64>` signatures
for these helpers. Keep wire formats explicit across compiler upgrades.
The word count describes a value passed inside Oil, without prescribing
a file format or a Wasm export ABI.

Check the exact operation in [HOST-1](../../agent/capabilities/) before
adding I/O. Its `os.stdin-byte` probe runs on the four native targets.
Both Wasm modes need caller-supplied input. Only Linux provides the tested
`os.clock` operation. The portable helpers work with supplied samples
on every path. Use `needs { native }` for workspace access and declare
`stdout` in callers that print. Windows uses `check --json` and plain
`build`. For Wasm pass `--locations` and optionally `--runtime` before
the ordered paths. See the [driver checks](../../tests/portable-03/).
