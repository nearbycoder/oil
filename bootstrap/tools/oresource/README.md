# oresource

Run this optional static pass after `oil check` to find stale handles
in callers of the [bounded arena](../../lib/arena/),
[owned storage](../../lib/owned/) and [scoped byte region](../../lib/regions/)
libraries. The freestanding Oil executable reads source and prints one
JSON report. It never runs or edits the supplied program.

## Try it

From the repository root with Bash on Linux x64, build to a new path.
Choose `oil-linux-arm64` on Linux ARM64.

```bash
cd bootstrap
d=$(mktemp -d)
tool=tools/oresource
"$tool/build.sh" "$d/oresource"
libs=(lib/arena/{arena,buffer,io}.oil lib/owned/{table,owner,vector,scope}.oil lib/regions/regions.oil)
seeds/oil-linux-x64 check "${libs[@]}" "$tool/examples/stale.oil"
"$d/oresource" --json "${libs[@]}" "$tool/examples/stale.oil"
"$d/oresource" --deny-unknown "${libs[@]}" "$tool/examples/fresh.oil"
"$d/oresource" lib/regions/regions.oil "$tool/examples/unknown.oil"
```

The [stale example](examples/stale.oil) passes the compiler and exits 1
from the analysis with three `use-after-reset` conflicts. Running the
compiled example prints 4, 4 and 116, the libraries' stale-handle errors.

| Use | Evidence | Repair |
| --- | --- | --- |
| `buf_len(arena, saved)` | `saved` aliases a buffer issued before `arena_reset(alias)` | Read the replacement buffer |
| `own_get(table, original, 0)` | `try status` confirms the saved `own_reset(table)` result | Use the new allocation in the same table |
| `region_copy(fresh, 0, alias, 0, 1)` | The third argument aliases the replaced key in the success arm | Use the new key, or copy out data before resetting |

The [fresh example](examples/fresh.oil) passes even with
`--deny-unknown` and prints three zeroes when run. The
[review example](examples/unknown.oil) has two unknowns. A helper receives
a key and the caller later uses it without checking a transfer result.

## Inputs and exits

```text
oresource [--json] [--deny-unknown] [--] [FILE ...]
```

JSON is the default. Use `--` before a leading dash in the first path or
`--help` for usage. Pass the same checked bundle in compiler order. The
[oindex](../oindex/) reader inserts one LF between files and skips `use`
directives without loading siblings. With no paths, supply one complete
bundle on stdin. Missing declarations can produce unknowns.

| Exit | Meaning |
| --- | --- |
| 0 | No conflicts, or help. Review any unknowns. |
| 1 | At least one conflict, or an unknown with `--deny-unknown` |
| 2 | Option, input, structural, limit or I/O error |

## How identities and outcomes work

The resolver links each direct call to a declaration. The contract table
covers 73 public handle operations. It checks the token sequences of
the eight library modules, including their private helpers, and requires
their dependencies. For example, `arena.oil` works alone, `buffer.oil`
requires it, and `io.oil` requires both. Owned vectors and scopes require
both `table.oil` and `owner.oil`. File names, comments and spacing do
not affect recognition. A callback, missing definition or changed module
cannot acquire a contract just by using an API name.

[model.oil](model.oil) stores each module's first function, declaration
count and 64-bit FNV-1a over the indexed tokens from the first declaration
through the last brace, appending a zero byte after each token. This
guards against accidental drift. It provides no authenticity guarantee.
Review changed library semantics before updating those entries.

A one-hop wrapper inherits the contract when its entire body is a direct
call to a reviewed declaration with every parameter passed exactly once,
unchanged and in order. For example, `fn clear(a:u64)->result needs{native}
{arena_reset(a)}` is modeled. A conditional wrapper or a helper that
extracts a result payload receives no inferred contract.

The pass also recognizes a `unit` wrapper with just one binding such as
`let _discard_reset = region_reset(key);`. Its outcome stays unknown.
With [`on_exit`](../../tests/native-cleanup/) the arguments run immediately
and the outer calls run in reverse order when the block ends. For example,
after `on_exit inspect(key);` a successful `try region_reset(key)` makes
the later cleanup stale if `inspect` forwards to `region_len`. Its diagnostic
points to `inspect` at registration, which can precede the invalidator in
the source. Other helpers receiving tracked handles yield `unknown-call`.

Local names have declaration tokens. A direct `let` alias, type annotation
or pair of parentheses preserves identity. Saved result aliases refer to
the original call, even if unwrapped after another operation. Calls take
effect after their arguments. A `try` confirms success for the remaining
statements of that block. In a result match only the `ok` arm confirms
success. The `err` arm of a normal reset leaves the old handle usable.
A cleanup error may instead be a forwarded body error. A successful
`finish` forwards its payload, including a handle it just invalidated.

| Successful operation | Handles invalidated |
| --- | --- |
| `arena_reset` | Earlier buffers, snapshots and marks from the same arena. The arena survives. |
| `arena_close` | The arena and its children |
| `arena_free`, `arena_rewind` | The freed buffer, or the target mark and later descriptors in that arena |
| `own_reset` | Earlier allocations and vectors from the same table. The table survives. |
| `own_move`, `own_release` | The previous owner. A move issues a fresh handle. |
| `own_end`, `own_finish`, `own_scope_finish` | The ended loan, or the scope and its registered loans |
| `region_reset`, `region_transfer` | The input key. The returned key is fresh. |
| `region_finish` | The specific loan or owner key |

The pass checks all modeled handle arguments, including both sides of
copies. Counts, byte values and offsets are excluded. It reports one
witness per argument, preferring a confirmed invalidation. Branch-local
effects stay out of sibling bodies and become uncertain at a join.

For [fixed arrays](../../tests/native-arrays/), the pass visits calls in
every literal element and in the receiver and replacement of
[`array_with`](../../tests/array-with/), even when a read selects another
slot. In `region_copy(dest, [0, 1][0], source, 0, 1)`, `source` remains
argument 3. The pass does not track identities through array slots, so
`region_len(keys[0])` reports `unknown-handle`.

The reader visits calls inside [interpolated fields](../../tests/native-interpolation/),
including `{try ...}` in `format`, and accepts generic enum qualifications,
empty alternatives and guarded arms. Enum payloads do not preserve handle
identities. Passing a tracked handle to a variant raises `unknown-call`.

## Report

Completed analyses have `schema: "oil.resource.v1"` and `ok: true`.
Read `status` (`conflict`, `unknown`, `clear` in priority order),
`conflicts`, `unknowns` and `count`. The unknown policy changes only
the exit code. `modeledDeclarations` counts recognized public operations,
`forwarders` counts exact wrappers and `calls` counts visits to modeled
calls outside their implementations.

* `files` records `path` (null on stdin), combined `start` and byte length
  `bytes`. Diagnostics follow evaluation order, then argument order.
* Each diagnostic has `kind`, `code`, `message` and `operation`. Its primary
  span selects the call name. `file` indexes `files` from zero. `byte` and
  exclusive `endByte` are zero-based within the file. `combinedByte`
  includes earlier files and separators. `line` and byte `column` start
  at one. `argument` counts from one and `argumentSpan` gives a half-open
  pair of combined byte offsets.
* Related spans use the same location fields when available. `owner`
  locates the enclosing function, `declaration` the callee, `binding`
  the immediate argument declaration, `origin` its producer or parameter
  and `root` the arena or table producer. `invalidator` and
  `invalidatorDeclaration` locate the invalidating call and its target.
  Wrappers also give `apiDeclaration` or `invalidatorApiDeclaration`.
* Conflict codes are `use-after-reset`, `use-after-close`, `use-after-free`,
  `use-after-rewind`, `use-after-move`, `use-after-release`, `use-after-end`,
  `use-after-finish` and `use-after-transfer`.

| Unknown code | Review needed |
| --- | --- |
| `unknown-api` | The operation has an API spelling without a reviewed target |
| `unknown-call` | A tracked handle or pending resource result crosses an unmodeled call |
| `unknown-handle` | The argument has no traceable identity, for example a computed key |
| `unknown-alias` | The relationship between roots or parameters is uncertain |
| `unknown-outcome` | An earlier invalidation may have failed or run conditionally |
| `unknown-loop` | A loop can invalidate an outer handle and revisit it |

Option errors use `oil.resource.v1`. Structural, input and limit errors
use the shared `oil.index.v1` envelope with `ok: false` and `error.code`.
A broken output stream can leave partial JSON.

## Limits and verification

This is a bounded, local check. A conflict is conditional on reaching the
modeled success path. Capacity, active loans, exhausted generations or
other runtime checks can make that path impossible. A clear report does
not establish memory safety. Keep runtime checks and run the compiler
first for syntax, types, scope and effects.

The pass follows each loop body once and skips simple literal dead arms,
zero-trip ranges and direct block exits. It checks cleanups on the single
modeled path through each block. It does not enumerate each possible
failed `try`, including skipped fields after a failed `format` field,
or solve arbitrary conditions, short-circuit reachability or
loop-carried values. It cannot
reconstruct handles from arithmetic, records, indirect calls, workspace
contents or merged expression results. Different parameters may alias.
Hidden effects, forged keys, overlapping workspace reservations and
unmodeled calls without a tracked argument can escape detection.
It checks stale uses, leaving loan exclusivity and cleanup obligations
to other checks.

The reader accepts up to 2 MiB of combined source, 524,288 tokens,
16,384 declarations and 8,192 nested delimiters. The pass permits 64
live names and 4,096 parameter, acquisition and invalidation rows per
function, 8,192 pending control headers and 8,192 diagnostics per report.
An access can scan all earlier invalidations in its function.

Run `bootstrap/tools/oresource/verify.sh` with Bash and Python 3.
It rebuilds the compiler in a temporary directory, compares both Linux
images, checks ELF layouts, executes the three samples and validates
reports against compiler-checked callers, API signatures, altered modules,
byte spans and limit cases. Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64`
on Linux ARM64 to a local user-mode emulator to rebuild with the second
host and compare images, runtime outputs, complete reports and exit codes.
