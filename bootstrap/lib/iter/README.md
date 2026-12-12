# Optional values and bounded byte slices

Build any of [options.oil](options.oil), [search.oil](search.oil) and
[fold.oil](fold.oil) with your program using a [Linux seed](../../README.md).
Each works independently. The algorithms use constant extra space and
reserve no workspace cells.

## Try the examples

From the repository root on Linux x64 or ARM64, run

```sh
cd bootstrap/lib/iter
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
"$oil" build --strict-borrows options.oil search.oil fold.oil ../ascii.oil \
    examples/digits.oil -o "$d/digits"
"$d/digits" v0.2-15
"$oil" build --strict-borrows fold.oil ../ascii.oil examples/alnum.oil -o "$d/alnum"
printf 'OiL-0.2!\n' | "$d/alnum"
```

[digits](examples/digits.oil) prints `mixed`, `first digit 0` and
`digit sum 8` on separate lines. It checks for exactly one argument of
at most 256 bytes. Missing and oversized inputs give different diagnostics
and exit status 2. Try `"$d/digits" ""` for an empty label with no first
digit. [alnum](examples/alnum.oil) reads binary stdin in chunks of up to
4,096 bytes and writes just the ASCII letters and digits in lowercase.
The command above writes `oil02` without a newline.

## Pure option operations

[Native options](../../tests/option/) have three concrete payload types.
In the table, each function takes the option first and a pure callback
second. Maps preserve the payload type. Filters and validators take a
predicate returning `bool`.

| Input | Map | Filter | Validate |
| --- | --- | --- | --- |
| `option<u64>` | `iter_map_u64` | `iter_filter_u64` | `iter_validate_u64` |
| `option<bool>` | `iter_map_bool` | `iter_filter_bool` | `iter_validate_bool` |
| `option<bytes>` | `iter_map_bytes` | `iter_filter_bytes` | `iter_validate_bytes` |

- A map calls the transform once on a present value. A filter keeps the
  value if its predicate passes. Both return `none` on absent input.
- A validator takes two more arguments, `missing` and `rejected`, of the
  same inferred type `E`. For example, `iter_validate_u64(value, test,
  missing, rejected)` returns `result<u64, E>`. It yields `ok(n)` for
  accepted inputs, `err(missing)` for `none` and `err(rejected)` for a
  failed predicate. No option operation invokes its callback on `none`.
- `iter_select<T>(flag, yes, no, missing)` returns the corresponding
  `T` for `some(true)`, `some(false)` or `none`. Ordinary arguments,
  including all alternatives and error values, are evaluated eagerly.

All 64 bits are available for a number or an error. A present zero,
false flag or empty string retains its tag.

## Search and classification

Pass the exact [slice](../../README.md#checked-slices) or subslice to
inspect. All operations on slice contents need `native`. Invalid views
return `err(22)` before any callback runs. Empty views at the end of a
buffer are valid. Predicates take `fn(u64) -> bool` and see byte values
from 0 through 255 in increasing index order.

| Call in [search.oil](search.oil) | Success |
| --- | --- |
| `iter_find(data, test)` | `IterSearch.Found(IterHit(index, value))` for the first match, or `IterSearch.End(length)` |
| `iter_any(data, test)` | Whether at least one byte matches, false on empty input |
| `iter_all(data, test)` | Whether every byte matches, true on empty input |
| `iter_classify(data, test, IterCases(empty, all_match, no_match, mixed))` | The corresponding caller-supplied value of type `T`, returned in `result<T, u64>` |

`iter_find` returns `result<IterSearch, u64>`. After handling the error,
use the pure projections `iter_index(search)` and `iter_value(search)`.
Both yield `option<u64>`. The index starts at zero relative to this
view. Only a completed search without a match yields `none`.

Searches stop reading bytes and calling the predicate at the first
decisive answer. Classification stops once it has seen both outcomes.
Oil folds have fixed iteration counts, so search uses blocks of 1, 2, 4
and successively more bytes. After a decision only the rest of that
block and the outer fold counters run. The outer fold takes at most
26 steps for the current 33,554,432-byte workspace.

## Folding and rewriting

| Call in [fold.oil](fold.oil) | Success in `result<u64, u64>` |
| --- | --- |
| `iter_count(data, test)` | Number of matches |
| `iter_fold(data, initial, step)` | Left fold, passing the accumulator first |
| `iter_filter_map_fold(data, initial, keep, transform, step)` | Left fold over transformed matches in one pass |
| `iter_map_in_place(data, transform)` | Length of the rewritten view |
| `iter_filter_map_in_place(data, keep, transform)` | Length of the compacted prefix, in original order |

A transform takes `fn(u64) -> u64` and a step takes
`fn(u64, u64) -> u64`. Rejected bytes skip both. The folds preserve
full-width intermediates and return `initial` if there are no steps.

In-place operations first validate every retained output. A value above
255 gives `err(34)` without changing the input. On success a second pass
repeats the pure callbacks and writes only the resulting prefix. Use
`subslice(data, 0, kept)` to restrict subsequent reads to that prefix.
Bytes beyond it retain their previous contents.

## Native limits and verification

- The [generic parameters](../../tests/generics/) `T` and `E` can be
  `u64`, `bool`, `bytes` or ordinary `slice`. The compiler requires concrete
  option payloads and concrete [callback signatures](../../tests/callbacks/).
  Pass a named pure function with unrestricted parameters, or forward an
  existing callback. Targets cannot capture locals, return a result or
  depend on a callback-taking helper. Compose calls as in the digits example.
- Read operations take `borrow data: slice`. In-place calls require an
  ordinary slice. [Strict borrowing](../../tests/exclusive/) rejects a
  write through a known alias during a loan. Separately constructed
  descriptors and raw workspace accesses can still overlap. Keep the
  input stable during a call, especially across the two rewrite passes.

Run `bootstrap/lib/iter/verify.sh` from the repository root with Python 3.
The [runner](tests/verify.py) builds both Linux targets, checks formatting
with [ofmt](../../tools/ofmt/), tests strict borrowing and invalid callers,
runs [short-circuit and boundary checks](tests/contracts.oil) and compares
[the binary probe](tests/probe.oil) with a Python model. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the path of the other
CPU's user-mode emulator to run both targets and compare each target's
executables byte for byte across seeds.
