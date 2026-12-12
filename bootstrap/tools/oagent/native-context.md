# Query Oil files with a native executable

`ocontext` reads one or more source files and prints one compact JSON object.
It runs directly without Bash, a compiler, a manifest or a lock file. It
never executes or modifies the supplied program.

## Build once

Run these commands from the repository root on Linux x64. For Linux ARM64
or Apple silicon, substitute `oil-linux-arm64` or `oil-macos-arm64` for the
seed. Use a new output path.

```sh
mkdir -p out
bootstrap/seeds/oil-linux-x64 build \
    bootstrap/tools/oindex/scan.oil bootstrap/tools/oindex/declarations.oil \
    bootstrap/tools/oindex/links.oil bootstrap/tools/oindex/query.oil \
    bootstrap/tools/oindex/buffer.oil bootstrap/tools/oindex/json.oil \
    bootstrap/tools/oagent/context.oil -o out/ocontext
out/ocontext --help
out/ocontext --deps main bootstrap/smoke.oil
```

The last command returns the source of `main`, its declared effects and
the signature of its dependency `cost`.

## Select a declaration

```text
ocontext (--impact | --deps) NAME [--] FILE ...
ocontext (--impact | --deps) --position FILE_INDEX LINE COLUMN [--] FILE ...
```

Supply all files in compiler order, including imports. Use `--` before a
path starting with a dash. `--impact` follows transitive callers and other
users of the declaration. `--deps` follows transitive dependencies.

In the [counter project](../../examples/project/), query the call to
`order` in `src/main.oil` to find which tests use it.

```sh
out/ocontext --impact --position 2 4 24 \
    bootstrap/examples/project/vendor/stock/order.oil \
    bootstrap/examples/project/src/receipt.oil \
    bootstrap/examples/project/src/main.oil
```

This finds `order` in file 0 and four callers, including three tests.
Replacing `--position 2 4 24` with `order` selects the same declarations.
Using `--position 1 6 16` on the variant `Filled` selects its enum `Order`.
Fields and constructor labels select their record. A generic type parameter
selects its declaring function or record, including the `T` in
`record Box<T>(item: option<T>);`.

The [private functions example](../../tests/private-functions/) has two
callbacks named `adjust`. A name-only query is ambiguous. Select the
callback argument in `right.oil` to follow its own generic `pick`.

```sh
out/ocontext --deps --position 1 5 33 \
    bootstrap/tests/private-functions/main.oil \
    bootstrap/tests/private-functions/right.oil \
    bootstrap/tests/private-functions/left.oil
```

The selected `adjust`, `pick` and `FACTOR` are all in file 1. A query
on `main` with `--deps` reaches both pairs of private functions. Their
signatures retain `private`. Use the declaration IDs to distinguish
rows with the same spelling. Keep files separate when providing inputs.

Select a constant by name or place the cursor on its definition or a
resolved read. The graph follows reads in initializers, range bounds
and function bodies. For example, query the
[frame protocol](../../tests/const/protocol/) from Bash with

```sh
out/ocontext --deps MAX_BODY bootstrap/tests/const/protocol/{units,frame,checksum,main}.oil
```

The result includes `MAX_BODY`, `WORD`, `HEADER` and `CAPACITY`. Each has
kind `const` and an empty effects list. Its signature keeps the declared
type and initializer with normalized spacing. The indexer leaves
evaluation and range checking to the compiler.

For a [callback parameter](../../tests/callbacks/), a bare function
argument adds a dependency on the supplied function. For example,

```sh
out/ocontext --deps main bootstrap/tests/callbacks/apply.oil
```

This selects `apply`, `compose`, `increment` and `double` along with
`main`. The signature for `apply` reads
`fn apply(f: fn(u64) -> u64, x: u64) -> u64`. A cursor on `increment`
in `apply(increment, 41)` selects its definition. The parameter call
`f(x)` inside `apply` has no single target. A cursor on that `f` or on
a forwarded callback parameter returns `no_symbol`.

[Option](../../tests/option/) signatures retain their payload type, such
as `option<bytes>`. The `some` and `none` markers and local match bindings
also return `no_symbol`. A function called inside `some(...)` remains a
dependency.

File indexes start at zero. Lines and UTF-8 byte columns start at one.
Each byte counts, including tabs and CR. LF starts the next line. The
cursor may land anywhere in the identifier. Coordinates take up to seven
decimal digits.

## Read the result

On success the process exits 0. The `oil.context.v1` object reports
`total`, `matched` and `omitted` declaration counts. The `declarations`
array stays in source order. Find the root by `distance == 0`. Other
distances count the fewest resolved references from the root in the
chosen direction. Only the root includes `source`, capped at 4,096 bytes
at a UTF-8 boundary. `sourceOmittedBytes` reports any truncation.

Each row has an ID for this input, a signature, declared effects and the
full half-open byte range `[start, end)` in `files[file]`. A position
query also includes the [indexer's cursor](../oindex/#choosing-a-query)
with the spelling, location and enclosing declaration ID. The `tests`
array lists selected test functions. No tests are run.

On a query or input error the process exits 2 and reports `ok: false`.
Read `error.code` for both `oil.context.v1` and shared `oil.index.v1`
diagnostics.

| Code | Meaning |
| --- | --- |
| `usage` | The selector, name or file list is malformed. |
| `missing_root` | No declaration has the requested name. |
| `ambiguous_name` | Several declarations share a name, including private helpers in different files or a model and a function. Select one by position. |
| `invalid_position` | A coordinate is malformed or outside the specified file or line. |
| `no_symbol` | The cursor is on a comment, literal, local value or other text without a declaration link. |
| `unresolved_reference` | A call, callback, nominal type, member or read in a constant declaration lacks a resolved target. This includes calls to builtins. |
| `cross_file_declaration` | A selected declaration spans files and has no single file-local range. |

Results cover only references resolved in the supplied files. Missing
inputs can leave edges out of the graph. The indexer accepts up to 2 MiB
of combined input and 524,288 tokens. It performs structural analysis
without type checking. Use [oagent](README.md) for a compiler-checked
snapshot of a locked application and verified patches.
