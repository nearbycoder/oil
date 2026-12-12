# odelta

Compare two snapshots of a freestanding Oil program to pick declarations to
review and tests to run first. The planner reads both snapshots, builds both
[oindex](../oindex/) reference graphs and prints a single JSON object. It
never executes the input, writes source files or reuses compiler results.

## Try it

Run this Bash example at the repository root. On Linux ARM64 substitute
`oil-linux-arm64` for the seed. On Apple silicon use `oil-macos-arm64`.

```sh
tmp=$(mktemp -d)
seed=bootstrap/seeds/oil-linux-x64
"$seed" build bootstrap/tools/oindex/{scan,declarations,links,buffer}.oil \
    bootstrap/tools/olint/builtins.oil bootstrap/tools/odelta/main.oil \
    -o "$tmp/odelta"
example=bootstrap/tools/odelta/examples
"$tmp/odelta" "$example/before.oil" "$example/orders.oil" -- \
    "$example/after.oil" "$example/orders.oil"
"$seed" check --json "$example/after.oil" "$example/orders.oil"
```

The [shipping rule](examples/after.oil) lowers the minimum order from six
items to five. The plan includes these fields.

```json
{
  "full": false,
  "reasons": [],
  "unchanged": ["delivery_cost", "test_large_order", "test_sku", "main"],
  "changed": ["free_shipping"],
  "added": [],
  "removed": [],
  "affected": ["free_shipping", "delivery_cost", "test_large_order", "main"],
  "tests": ["test_large_order"]
}
```

`delivery_cost` is byte-identical but calls the edited rule. Both its callers
need review. `test_sku` has no dependency on the rule. The selected test
still exercises six items, so the new boundary at five deserves its own test.

## Input and output

```text
odelta BEFORE AFTER
odelta BEFORE... -- AFTER...
odelta --help
```

Supply one or more paths per side, each list in compiler order. Use an empty
file for an empty snapshot. For a single file on each side the separator is
optional. Each occurrence of a path is read once in argument order. Compare
stable copies if other processes may be writing to the same paths.

Success returns `oil.delta.v1` with `ok: true`. The `before` and `after`
objects each count `files`, `bytes`, `tokens` and `declarations`. Byte counts
include a single synthetic LF between adjacent files on the same side.

* Shared functions, records, enums and constants match by exact name across
  the bundle. A `private fn` matches by name within a [paired file](#file-local-helpers).
  Model names include a `model ` prefix because a function can have the
  same name. Renames appear in both `removed` and `added`.
* `unchanged` and `changed` compare the exact bytes of matched declarations
  from the first token (including `export` or `private`) through the closing
  brace or semicolon. Every interior space, comment and literal counts.
  Positions and trivia between declarations are outside the comparison.
  Hash buckets accelerate name lookup. Identifier and declaration equality
  always use actual source bytes.
* `affected` contains added and changed declarations plus current callers
  reached transitively from additions, changes and removals. The traversal
  follows incoming edges in both snapshots, including callbacks and nominal
  types. An edge that vanished with its target can still reach a surviving
  caller. A caller that now resolves to a different private helper is also
  affected, even if its bytes are unchanged. Each current declaration
  appears at most once, even in cycles.
* `tests` is the subset of `affected` with a runnable [oproject](../oproject/)
  signature. The name starts with `test_`, the function is shared, takes
  no parameters, declares no effects and returns `bool`.
* Name arrays follow the new source order, except `removed` which follows
  the old order. A removed test can only appear in `removed`.

## File-local helpers

If two files each define `private fn adjust`, the report lists
`private[0] adjust` and `private[1] adjust`. The zero-based index refers
to the AFTER path list, except in `removed` where it refers to BEFORE.
Reordering the same paths changes the displayed indices. Editing just one
helper selects its own callers. Switching between shared and private
visibility removes the old name and adds the new one.

To compare separate copies of a program, `odelta` pairs files once for
all private helpers. It pairs exact path arguments first, then remaining
files with identical contents, then remaining files with the same basename.
Each pass breaks ties in argument order and uses each input at most once.
Any remaining replacements pair in order. When several files change both
name and contents, list their replacements in corresponding order. The
planner cannot infer those moves from the two snapshots alone.

## Conservative plans and limits

If either snapshot contains a `use` directive, `reasons` includes `imports`.
The planner does not resolve files from a project manifest. An unresolved
call, callback, annotation, field, variant or capability can add
`unresolved`. The planner recognizes [known builtins](../olint/builtins.oil)
and assumes a fixed toolchain. With either reason, `full` is true and
`affected` covers every current declaration. Classification still uses
exact bytes.

A successful plan describes structural dependencies inside these inputs.
It cannot establish that a program compiles, that a test covers the edited
behavior, or that compiler work can safely be skipped. The indexer accepts
partial bodies and does not check types, effects, dependency versions or
callers outside the bundle. Check the whole program and run the full suite
before accepting a change.

The two snapshots share a 2 MiB source limit and a 524,288-token limit.
Each can contain up to 16,384 files and 16,384 declarations. Other
[oindex limits](../oindex/#scope-and-verification) apply. Usage errors
return `oil.delta.v1` with `ok: false` and exit 2. Input and structural
errors exit 2 with the indexer's `oil.index.v1` diagnostic and no plan.
File-local positions address the reported path. Combined byte offsets
count the first snapshot followed directly by the second.

Run `bootstrap/tools/odelta/verify.sh` with Python 3 for integration tests.
On Linux set `QEMU_AARCH64` or `QEMU_X86_64` to a user-mode emulator to
compare both targets and both seeds.
