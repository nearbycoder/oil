# Guarded call and effect repairs

Use the [checkout driver](orepair) to [repair missing effects across a
locked project's callers](effects.md). It takes a proposed body edit,
shows why each function needs a new capability and checks the entire
project before a separate approval and apply step. The
[three-package shipping example](shipping/) adds route tracing and then
restores the original sources and lock.

## Native call repairs

The executable built by [build.sh](build.sh) is a freestanding Oil
program for individual call diagnostics. It reads one
[seed check report](../../tests/call-diagnostics/) from stdin and proposes
at most one edit. It opens only the source paths supplied on the command
line, reads them without writing and never executes the program.

## Try it

Run from the repository root on Linux x64. Choose the matching seed on
Linux ARM64 or Apple silicon. The build destination must be new.

```sh
work=$(mktemp -d)
oil=bootstrap/seeds/oil-linux-x64
tool="$work/orepair"
bootstrap/tools/orepair/build.sh "$tool"
printf '%s\n' 'fn limit(n:u64,flag:bool)->u64{if flag {n} else {0}}' > "$work/lib.oil"
printf '%s\n' 'fn main()->unit needs {stdout}{print(limit(5,"true"))}' > "$work/app.oil"
set -- "$work/lib.oil" "$work/app.oil"
snapshot=$("$tool" snapshot "$@")
"$oil" check --json --detail "$@" > "$work/report.json" || test "$?" = 2
"$tool" propose "$snapshot" "$@" < "$work/report.json"
```

The example proposes replacing the six bytes `"true"` with the four bytes
`true`. The checker exits 2 for a failing check. Keep its stdout and the
snapshot together. Pass the same paths in the same order to all commands.

## Contract

`orepair snapshot FILE...` prints the lowercase SHA-256 of the concatenated
`path NUL contents NUL` pairs, including every path exactly as supplied.
Take it **before** checking a stable copy. `oil.check.v1` contains no digest,
so creating a new snapshot for an old report cannot establish freshness.
The snapshot covers explicit files only. Use a complete ordered file list
without implicit imports. There is no filesystem lock or report authentication.

`orepair propose SNAPSHOT FILE...` writes one `oil.repair.v1` JSON object.
Inspect `status` even when the command succeeds.

| Status | Exit | Result |
| --- | --- | --- |
| `proposed` | 0 | `snapshot`, `code` (`call.type`), `rule` and one element in `edits` |
| `clean` | 0 | Successful checker report |
| `unsupported` | 0 | No safe rule, for example `missing_argument`, `excess_argument`, `ambiguous_boolean` or `cross_file` |
| `rejected` | 2 | Invalid input, stale snapshot, inconsistent location or source, or a resource limit |

All non-proposals have a `reason` and `edits: []`. A proposed edit contains
`file`, `sha256` of that entire file, zero-based file-local `byte` and
exclusive `endByte`, `expected` (the exact old text including quotes)
and `replacement`. Both texts are JSON strings. Offsets count UTF-8 bytes.

1. Verify the ordered snapshot again. Resolve `file` against the original
   input list and compare its raw bytes with the file digest.
2. Require `0 <= byte < endByte <= file length` and an exact match of
   `source[byte:endByte]` with the UTF-8 encoding of `expected`.
3. Splice the replacement into a private copy. Recheck the whole input,
   then build and test before accepting the change. The seed stops at
   the first error. Start a fresh pass if another error surfaces.

## Supported repairs and limits

* Every repair requires a single bare `bytes` literal as the whole argument.
  `unquote.bool` accepts exactly `"true"` or `"false"` for a `bool`.
* `unquote.u8`, `unquote.u16`, `unquote.u32` and `unquote.u64` accept
  decimal digits from zero through the declared type's maximum, with no
  redundant leading zeros. For a `u8` parameter, `"255"` becomes `255`
  and `"256"` produces no edit.
* The tool checks local and combined offsets, line and byte column,
  token boundaries, callee, argument index, parameter name and declared
  type. It checks that the parameter belongs to the unique top-level
  function of that name in its file. A private receiver must be local
  to the caller. Earlier parameters can contain grouped bounds such as
  `u8[0..=(LIMIT+1)]` and commas in type arguments.
* Earlier [fixed arrays](../../tests/native-arrays/) can be `[u64; N]`
  for a single digit from 1 through 8. A
  [checked update](../../tests/array-set/) can pass
  `result<[u64; N], u64>` for 1 through 7. For example, given
  `a: [u64; 2], r: result<[u64; 2], u64>, tag: option<bool>, n: u8`,
  only the last argument of
  `take([1,2], array_set([1,2],0,7), some(true), "42")` can change.
  The scanner matches brackets and counts elements of direct literals,
  including those passed directly to `ok` or as the first argument to
  `array_set`. The compiler resolves names and checks expression types.
  Named, computed and zero-padded lengths in the declaration stop the
  proposal with `declaration_mismatch`.
* Earlier [signed integers](../../tests/signed-narrow/) can be `i8`, `i16`,
  `i32` or `i64`. For a range such as `i8[-10..=5]`, the scanner checks
  both decimal endpoints against the width and requires them in order.
  Earlier [options](../../tests/option/) must be `option<u64>`,
  `option<bool>` or `option<bytes>`. Signed and option arguments stay
  untouched. For parameters `x: i16, tag: option<bytes>, flag: bool`,
  `show(-2, none, "true")` can become `show(-2, none, true)`.
* An earlier [result with an optional success](../../tests/result-options/)
  counts as one parameter. The scanner requires `result<option<T>, u64>`
  with `T` spelled `u64`, `bool` or `bytes`. It checks a direct
  `ok(some(literal))` against that payload and leaves names and computed
  values to the seed. For `r: result<option<bytes>, u64>, flag: bool`,
  `show(ok(some("true")), "true")` can become `show(ok(some("true")), true)`.
  The result itself never qualifies for an edit.
* An earlier [generic record](../../tests/generic-options/) counts as
  one argument, including when it stores an `option<T>`. For
  `record Box<T>(item: option<T>);` and parameters `b: Box<bool>, n: u8`,
  `take(Box(some(false)), "42")` can become `take(Box(some(false)), 42)`.
  For a generic function, **every** type parameter must occur as a type
  argument of an earlier record. For example, given
  `record Entry<K,V>(key: K, item: option<V>);`, the scanner accepts
  `fn take<Key>(e: Entry<Key,bool>, n: u8)`. The seed checks the record
  declaration, infers `Key` and checks the optional payload. Changing
  `n: u8` to `n: Key` prevents repair even if the seed infers `u64`.
* An earlier [callback](../../tests/callbacks/) such as
  `fn(u64, bool) -> u64` counts as one parameter. The scanner accepts zero
  through sixteen `u64`, `bool`, `bytes` or `slice` inputs. The return
  type can also be `unit`. The seed checks the callback name, type and
  purity. No rule edits a callback or a call through one.
* The scanner leaves evaluation of unsigned bounds to the seed. It skips
  a repair when the **target** has a bracketed range, even `u8[0..=255]`.
  Without a source declaration it recognizes only the `u64` arguments
  of `wrap_add`, `wrap_sub`, `wrap_mul`, `sat_add` and `sat_sub`.
* No insertion, argument removal, truthiness conversion, escape decoding
  or expression evaluation. `"yes"`, a missing flag and even a constant
  surplus argument produce no edit.
* Up to 2,048 files, 4,096 bytes per path, 3 MiB total including snapshot
  framing, no NUL in source, and 524,288 scanner tokens per inspected file.
  Reports are limited to 64 KiB, 512 JSON tokens and 16 levels of nesting.

Run [verify.sh](verify.sh) with Python 3. It checks real seed reports,
independently verifies hashes, rechecks and runs temporary candidates,
and exercises malformed reports, stale inputs and side effects. On Linux
set `QEMU_AARCH64` or `QEMU_X86_64` to run the other architecture as well.
