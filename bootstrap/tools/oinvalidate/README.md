# Compare declaration dependencies with oinvalidate

[BUILD-2](../../../docs/oil-0.3.md#4-make-the-first-edit-fast) answers which
declarations and tests an edit can affect. It resolves both input graphs,
checks the complete sources twice and prints one `oil.invalidate.v1` JSON
object. It works offline and never executes the input program, changes the
project, reads a build cache or publishes a binary.

## Compare two locked projects

Run from a checkout with Python 3.8+ and an executable temporary directory.
The example edits one of two files containing a private `charge` helper.
It uses the [BUILD-1 fixtures](../../../bench/agent/edit-oracle/).

```sh
set -eu
work=$(mktemp -d)
fixtures=bench/agent/edit-oracle/fixtures.py
python3 -B "$fixtures" small base "$work/before"
python3 -B "$fixtures" small body "$work/after"
bootstrap/tools/oinvalidate/oinvalidate project "$work/before" "$work/after" > "$work/report.json"
python3 - "$work/report.json" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    report = json.load(f)
for d in report["declarations"]:
    if d["distance"] is not None:
        print(d["distance"], d["id"], d["reasons"], d["causes"])
print(report["tests"]["affected"])
PY
```

The root of the change is `zone0::zone0.oil::charge`. Both leaves of
zone zero call it. Their common caller contributes to `network::network`,
which reaches `network::test_network` and `app::display`, then `app::main`.
The comparison invalidates eight declarations. The other zone's private
helper and all its callers within that zone remain reusable.
Only `network::network.oil::test_network` appears in the affected test list.

Both directories must pass [opack](../opack/)'s exact lock check. The driver
joins `graph-locked` with `snapshot-locked --manifest-digest` only when the
manifest digest, ordered paths and every source digest agree. Each side uses
its own private copies for indexing and checking. Keep the original trees
stable during capture. A stale lock stops the comparison. Review intentional
lock changes separately with [oproject](../oproject/).

## Compare ordered sources

```text
oinvalidate project BEFORE_DIR AFTER_DIR
oinvalidate sources [--package NAME] BEFORE_DIR AFTER_DIR PATH... [-- AFTER_PATH...]
```

For an example without the frozen corpus, compare the same sources twice.

```sh
project=bootstrap/examples/project
bootstrap/tools/oinvalidate/oinvalidate sources "$project" "$project" \
    vendor/stock/order.oil src/receipt.oil src/main.oil
```

Supply each side's files separately in dependency-first order. Omit the
separator to use the same list twice. The driver groups explicit inputs in
one package called `sources`. Pass `--package transit.core` to give a shared
record the identity `transit.core::Route`. A name can contain ASCII letters,
digits, hyphens and underscores in nonempty dot-separated components.
Locked mode takes package names directly from Oil.pack.

Explicit mode ignores any project files in the original directories.
It checks the ordered list against a temporary one-package manifest and
lock. Use [opack source paths](../opack/#project-format) relative to each
directory. List each file once and include every sibling import ahead of its
importer. Missing imports, reordered imports, symlinks below the root,
split declarations and duplicate paths fail. The [oindex](../oindex/) and
opack limits both apply, including 2 MiB of source per side with one LF
between files, 524,288 tokens, 16,384 declarations and 1,024 files.

From Python, add this tool directory to the module search path and use
`from invalidate import compare`. Call `compare(before, after)` with two
directories for locked mode. Add a third positional argument for ordered
paths, a fourth for a different candidate list and optionally
`package="transit.core"` for source mode. The return value is the report
dictionary, including failures. Inspect `ok` and `reuseAllowed`.

## Read the evidence

The driver builds [index.oil](index.oil) from the [osession](../osession/)
snapshot reader and oindex's scanner, parser and reference resolver.
The same host seed checks both sides with
`check --json --all --must-use --strict-borrows`. The report records
`compiler.target`, the exact seed's `compiler.sha256` and `compiler.flags`.
The checker sees each original path separately. For libraries it also
gets an empty entry point marked by `syntheticMain`. An application that
loses its entry point still has to pass an application check. A trailing
model supplies its own entry point.

* `before` and `after` contain the ordered `modules`, `packages`, `root`,
  `tests` and full `check` result. Locked comparisons also include
  `manifestSha256` and `lockSha256`. `sessionSnapshot` is osession's SHA-256
  of ordered path NUL source NUL pairs. `snapshot` hashes the package graph,
  lock and manifest digests when present and `sessionSnapshot`, encoded
  together as compact JSON with sorted object keys. It identifies the
  inputs independently of their directory and compiler.
* `declarations` follows candidate order, then old order for removals.
  The stable `id` is `package::name` for shared declarations,
  `package::path::name` for file-private helpers and
  `package::model name` for models. Renames and package transfers are
  removals and additions. Each row has `before` and `after` evidence, with
  `null` for an absent side. Within each side `sourceId` is the zero-based
  osession declaration ID for that snapshot only. `file` indexes `modules`.
  `start` and exclusive `end` delimit the declaration in file-local bytes.
  `byte` addresses its name, and `line` and `column` count from one in bytes.
  The declaration's `sha256` covers its exact source span.
* Compare structured `signature`, sorted `effects`, ordered `layout`,
  `constant` expression or `model` fields directly. Signatures retain
  generic parameters, concrete annotations, bounds, borrowing and exports.
  `bodySha256` hashes function tokens inside the braces, separated by NUL.
  Comments and formatting drop out while string contents remain intact.
  Each resolved reference in `dependencies` records its stable `target`,
  `kind`, declaration `part` and file-local `byte`. A changed target set
  matters even when the entire caller has identical bytes.
* `tests` groups test identities as `added`, `removed`, `affected`,
  `reusable` and `blocked`. Each shared `test_*` function has a `testId`
  made from package, path and name, plus a `runnable` flag for the pure,
  zero-argument bool signature. A move changes the identity even within
  a package. The affected list includes new identities. A private test
  helper participates only in the declaration graph.

| Declaration status | Meaning of reasons |
| --- | --- |
| `added`, `removed` | The stable ID occurs on one side only. |
| `changed` | At least one of `kind`, `signature`, `body`, `effect`, `layout`, `constant`, `model` or `dependencies` differs. |
| `invalidated` | A resolved dependency changed directly or transitively. |
| `reusable` | The declaration is `unchanged` or only its `location` or `trivia` changed. |
| `blocked` | A rejected snapshot prevents reuse of an otherwise unaffected declaration. |

The top-level `invalidated` list includes all direct changes, removals and
transitive consumers. A breadth-first walk follows incoming references
from **both** versions, including vanished edges, callbacks, constants in
types and nominal fields. Each direct change has `distance` zero. For an
indirect change, follow a member of `causes` with a distance one smaller
to reconstruct a shortest path. `causes` lists all directly referenced
invalidated IDs. Unaffected declarations have a null distance.
`locationChanged` flags a moved declaration span or name independently
of dependency invalidation. Refresh positions and maps when sources move.

## Failure and reuse boundaries

Exit 0 requires a checked candidate. Exit 1 reports a compiler rejection.
Exit 2 covers usage, input, lock, tooling or index failures. Read `error`
on failure. When the checker rejects indexable code the report still
shows the change and its callers. A structural failure that prevents a
complete graph yields no plan. A valid rollback from an indexable failed
edit succeeds. Whenever either check failed, `reuseAllowed` is false,
`reusable` is empty and surviving unaffected rows are `blocked`.

Reuse here means unchanged declaration dependencies under the same
compiler, target and checks. The graph describes possible behavior inside
the indexed bundle. It does not predict executed paths, prove identical
machine code, enumerate inferred compiler specializations or authorize
skipping clean checks. This tool performs no compiler cache hits. Run
the full test suite separately. An inverted assertion can pass compilation
and keep its ID while appearing as an affected test.

## Verify

Run `bootstrap/tools/oinvalidate/verify.sh` at the repository root. The
independent tests cover locked and explicit inputs, callback shadowing,
rebinding, generics, ranges, models, locations, missing sources and
rejections. On Linux set `QEMU_AARCH64` or `QEMU_X86_64` to compare
representative host and guest reports. Only the helpers and compiler run
under emulation. The driver uses host Python.

When BUILD-1 is present, the verifier checks exact declaration sets and
test identities for every small and large edit. It compares complete
checks against the frozen evidence on the matching compiler. To run from
an independent checkout, pass `--oracle /path/to/fixtures.py` with
`v0.2.0.json` alongside it. The verifier reports a skip if no corpus is
available and no explicit path was requested.
