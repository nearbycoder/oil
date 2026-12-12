# Verified call repairs

`ofix` checks an ordered list of files, asks [orepair](../orepair/) for
one guarded unquote at a time and rechecks the whole program after every
edit. It returns a JSON patch against the **original** bytes. All edits
happen in a private temporary directory. The driver never builds or runs
your program, runs tests from it, or writes a patch into your checkout.

## Try it

Run from the repository root on Linux x64, Linux ARM64 or Apple silicon.
The Bash driver builds the two Oil helpers with the checked-in host seed.
It needs an executable temporary directory and ordinary local file utilities.

```sh
work=$(mktemp -d)
printf '%s\n' 'fn limit(n:u64,flag:bool)->u64{if flag {n} else {0}}' > "$work/lib.oil"
printf '%s\n' 'fn main()->unit needs {stdout}{print(wrap_add(limit("42","true"),"1"))}' > "$work/app.oil"
bootstrap/tools/ofix/ofix --max-edits 3 "$work/lib.oil" "$work/app.oil"
```

The checker finds `"true"` first. Three edits and four checks produce a
clean candidate with `wrap_add(limit(42,true),1)`. Only `app.oil` appears
in `dirtySources`. Try a budget of one to see the remaining diagnostic.

```text
ofix [--max-edits N] [--snapshot SHA256] [--] FILE...
```

The budget defaults to 8 and accepts 0 through 64. Zero checks the input
and classifies the first error without applying any edit. A check after
the last allowed edit can still report success or an unsupported error.
Use `--` before a leading dash in a filename. There is no stdin source,
external report option, manifest lookup or in-place mode.

## Reading the result

The command prints one `oil.fix.v1` object. Only a successful final
`oil check --json --detail` sets `ok` to true.

| Status | Exit | Meaning |
|---|---|---|
| `clean` | 0 | Original input passed |
| `repaired` | 0 | The replayed candidate passed |
| `budget` | 1 | A further safe edit was available at the limit |
| `unsupported` | 1 | No safe rule for the first remaining error |
| `rejected` | 2 | Input, snapshot, tool or verification failure. See `stage` and `reason`. No patch is returned. |

* `snapshot` and `candidateSnapshot` are SHA-256 digests of the ordered
  `path NUL contents NUL` pairs, using each argument exactly as supplied.
  They match `orepair snapshot` on those names and bytes. Pass the original
  lowercase digest with `--snapshot` to reject stale or reordered inputs.
* `patch` is an array of non-overlapping edits in input order and descending
  offset within each file. `byte` and exclusive `endByte` are zero-based
  original file byte offsets. `step` is the one-based discovery order.
  Each edit includes `file`, `rule`, `expected` and `replacement`.
  The rule preserves the checked parameter type. For example, `"42"`
  passed to a `u16` parameter gets `unquote.u16`.
* `dirtySources` lists only changed files, once each in input order.
  Each row has `file`, original `sha256` and `candidateSha256`.
* `checks` counts the initial check and each recheck. `remaining` is the
  final [oil.check.v1 report](../../tests/call-diagnostics/), including
  declaration locations when available. Its coordinates address the
  **candidate**. The checker stops at the first error. Exit 1 preserves a
  verified partial patch even though the candidate still fails.

Before accepting a patch, verify the original snapshot and file hashes.
Work on fresh copies. Apply the edits in array order, requiring an exact
byte match for each UTF-8 `expected` string. Check the candidate digests,
then review, check and test the result. Passing a type check does not
establish intended behavior.

## Bounds and safeguards

* Supply all files explicitly, including every transitive `use` dependency.
  Use exactly the same directory spelling for siblings. The driver groups
  copies by that prefix, preserving basenames in otherwise empty directories.
  An unlisted import cannot pull in a file from the original directory.
  Duplicate files (including hard links), final symlinks, non-regular files,
  malformed UTF-8 paths and NUL in source are rejected.
* Each pass takes a new ordered snapshot before checking. The guarded splice
  verifies that snapshot, the file digest, the exact span, the literal and
  both strings from the proposal. It checks the rule and full source-set
  coordinates (`file`, `byte`, `endByte`, `combinedByte`, `line` and `column`)
  against the compiler diagnostic and confirms parameter ownership in the
  unique top-level `fn` header for `callee` at `argumentIndex`. It rejects
  inferred and bounded targets. A `private fn` is visible only
  to calls in the same file. The guard rejects `private` modifiers split
  across files and prevents a cross-file declaration from overriding a
  same-file `fn` of the same name.
* Under the [orepair rules](../orepair/#supported-repairs-and-limits),
  canonical decimal literals must fit the declared `u8`, `u16`, `u32` or
  `u64`. A `u8` accepts `"255"` and refuses `"256"`. Bracketed ranges
  such as `u8[0..=255]` stay untouched. Only `"true"` and `"false"` qualify
  for `bool`. Missing, excess or ambiguous arguments, direct callback calls,
  inaccessible private receivers or callbacks from other files, and
  expressions with side effects stay intact.
* For `fn apply(f: fn(u64) -> u64, n: u8) -> u64 { f(n) }`, a call
  `apply(inc, "42")` can become `apply(inc, 42)` when the seed accepts
  `inc`. The proposer, splice guard and replay each count the entire
  callback signature as one parameter. The same checks allow earlier
  signed integers and scalar options. For `x: i8[-1..=2], y: option<u64>, n: u8`,
  only the last argument of `take(-1, none, "42")` changes.
* An earlier [optional success](../../tests/result-options/) can be
  `result<option<T>, u64>` for concrete `u64`, `bool` or `bytes`.
  The proposer, guard and replay check both nested types and count the
  result once. For `r: result<option<u64>, u64>, n: u8`, the call
  `take(ok(some(7)), "42")` can become `take(ok(some(7)), 42)`.
* An earlier [generic record](../../tests/generic-options/) such as
  `Box<bool>` counts once. For `fn take<K>(e: Entry<K,bool>, n: u8)`,
  `take(Entry(7, none), "42")` can become `take(Entry(7, none), 42)`.
  The proposer, splice guard and replay require each function type
  parameter to occur in an earlier record's type arguments. A target
  declared as `n: K` stays untouched.
* An earlier `[u64; N]` or `result<[u64; N], u64>` counts as one
  parameter. The scanner requires a single digit from 1 through 8 for
  arrays or 1 through 7 for checked results. With
  `a: [u64; 2], v: option<bool>, n: u8`, the call
  `take([1,2,], some(true), "42")` can become
  `take([1,2,], some(true), 42)`. The guard rejects mismatched delimiters
  and conflicting literal lengths. Computed or named lengths in a
  parameter type cause `declaration_mismatch` and an empty patch.
* Before publishing, the Oil helper rereads the originals, checks freshness,
  revalidates every journaled proposal and saved diagnostic (including
  intermediate file digests, source-set coordinates, parameter ownership and
  `private fn` visibility) as well as any terminal budget proposal and final
  diagnostic, maps each edit back through earlier deletions and independently
  replays all quote removals.
  It compares lengths and SHA-256 against **every** checked copy,
  including unchanged files, before emitting any patch bytes.
  Use stable inputs and trusted directories and tools. There is no
  filesystem lock or OS sandbox.
* At most 2,048 files, 4,095 bytes per path and 3 MiB per framed snapshot,
  including the private paths. The host argument limit and the checker and
  orepair limits also apply. The budget bounds edit count, not elapsed time.
  Syntax support follows the checked-in host seed.

Run [verify.sh](verify.sh) with Python 3. The suite replays returned patches
and compares fresh checker output, tests stale and malformed inputs and
verifies that application side effects never run. Set `QEMU_AARCH64` or
`QEMU_X86_64` on Linux to exercise the helper protocol with the other
architecture's seed as well.
