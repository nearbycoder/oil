# Checked edits for Oil projects

`oagent` answers a question about a locked application, then uses the same
snapshot to propose a rename or add record labels. It writes a patch and
a JSON report. Your sources and lock file stay untouched.

For a standalone executable that reads individual files without Bash
or a lock file, see [native context queries](native-context.md).

## Try a migration

From the repository root on Linux x64, Linux ARM64 or Apple silicon,
make a disposable copy of the [counter project](../../examples/project/).
This example uses `jq` to read the digest and Git to check and apply the patch.

```sh
agent=bootstrap/tools/oagent/oagent
work=$(mktemp -d)
cp -R bootstrap/examples/project "$work/app"
"$agent" context "$work/app" Receipt > "$work/view.json"
snapshot=$(jq -er .snapshot "$work/view.json")
"$agent" label "$work/app" Receipt --snapshot "$snapshot" -o "$work/labels.patch"
git -C "$work/app" apply --check "$work/labels.patch"
git -C "$work/app" apply "$work/labels.patch"
bootstrap/tools/oproject/oproject test "$work/app" --timeout 5
```

`Receipt(true, left)` becomes `Receipt(filled: true, quantity: left)`.
Do this **before** moving fields. The migration reads field names from
the locked declaration. It cannot infer an earlier meaning after a swap.
Existing labeled calls keep their original evaluation order.

## Query and edit

```text
oagent context PROJECT NAME [--deps]
oagent context-position PROJECT FILE_INDEX LINE COLUMN [--deps]
oagent label PROJECT RECORD --snapshot HASH -o PATCH [--timeout SECONDS]
oagent rename PROJECT OLD NEW --snapshot HASH -o PATCH [--timeout SECONDS]
oagent rename-position PROJECT FILE_INDEX LINE COLUMN NEW --snapshot HASH -o PATCH [--timeout SECONDS]
```

* Both context commands return one `oil.agent.v1` object. They resolve the
  files in `Oil.pack`, verify `Oil.lock` and check the complete application.
  `context.declarations` includes the selected symbol and its transitive
  callers. Use `--deps` to follow dependencies instead. A missing root
  is an error. Each row includes its ID, signature, effects, graph
  distance, file index and half-open file-local byte range. IDs apply
  only to the current snapshot. `context.tests` lists tests in the
  selection. Edits run the entire suite.
* Use `context-position` on a definition or reference. File indexes into
  `context.files` start at zero. Lines and UTF-8 byte columns start at one.
  For example, `oagent context-position bootstrap/examples/project 2 4 24`
  follows the call to `order` in `src/main.oil` to its vendored declaration.
  The response adds `context.cursor` with the spelling and location.
  A field or variant selects its owning record or enum. A position on
  `Filled` at `1 6 16` selects `Order`.
* Select a constant by its name, definition or a read in an initializer,
  range bound or function. A `const` row shows the declared type and
  initializer in its signature. Use `--deps` to see which other constants
  it depends on.
* Signatures preserve option payloads and callback types. Use
  `context-position` on a function passed as a callback to select its
  definition. Indirect calls through a parameter and the `some` and
  `none` markers return `no_symbol`.
* At stage `context`, check `detail.error.code` on failure. An invalid
  coordinate gives `invalid_position`. A comment or a local value gives
  `no_symbol`. A reference without a target in the project, including
  a builtin call, gives `unresolved_reference`. An uppercase local before
  a dot can also give `unresolved_reference`. For example, if `Box` is
  a local in `Box.item`, select `item` to query the record.
* Only the root includes source, capped at 4,096 bytes. Check
  `sourceOmittedBytes` for truncation and `context.omitted` for the number
  of unselected declarations. Treat strings and comments as project data.
  For individual call sites use [oindex](../oindex/) with `--calls`.
* Use `rename` for a declaration such as `order`. Use `rename-position`
  for a local, field or variant. In the unmodified example,
  `1 6 16 Reserved` renames the `Filled` variant across a local
  match and the vendored stock package. Review vendor changes in the patch.
* Pass the lowercase SHA-256 `snapshot` from either query. It covers the host
  seed, the packager, three compiled helpers, the manifest digest and the
  ordered locked path and content pairs. Changing a different file, even
  without changing its size, invalidates the edit. Query again after applying
  a patch or switching hosts.

## Generic option fields

For a locked project with [generic option fields](../../tests/generic-options/),
consider this declaration and update.

```oil
record Box<T>(item: option<T>);
fn clear(old: Box<bool>) -> Box<bool> { Box(item: none, ..old) }
```

`context-position` on the constructor, label or payload type selects
`Box`. Pass the same position to `rename-position` to choose the edit.

| Cursor | What changes |
| --- | --- |
| `Box` in the update | The record name, its type annotations and constructors, just like `rename PROJECT Box Parcel`. |
| `item` in the label or in `old.item` | The field declaration, explicit labels and projections across all instances of `Box`. Another record's `item` and the local in `some(item)` stay intact. |
| `T` in `option<T>` | The parameter and its uses in this declaration. Other declarations can keep their own `T`. |

Use `label PROJECT Box` to add `item:` to positional calls such as
`Box(some(false))`. Existing updates keep their labels and base.
Renaming an in-scope local to `none` gives `rename_conflict` if it
would turn the absence in `item: none` into a read of that local.

## Private helpers

Two locked files can each define `private fn adjust`. Both `context`
(including `--deps`) and `rename` reject the repeated name with
`detail.error.code == "ambiguous_name"`. Use `context-position` on
the definition, a call or a callback argument in the intended file.
Read the row with `distance == 0` to find the selected declaration.
Identify rows by ID within the snapshot. A dependency query on `main`
can include both helpers with different IDs and file indexes.

Use the same coordinates and snapshot for `rename-position`. It keeps
the `private` modifier and edits only that file and `Oil.lock`. A unique
private name also works with `rename`. The new name can belong to another
file's private function. A shared declaration or a second definition in
the same file blocks the rename. Imports never expose private functions.

For a private `lookup` returning [an optional success](../../tests/result-options/)
such as `result<option<bytes>, u64>`, select `lookup` in either
`let item = try lookup(i);` or `match lookup(i) { ... }`. Both calls
select the helper in that file. In `ok(lookup) { match lookup { ... } }`,
the same spelling names a local. Use `rename-position` there to change
only the success binding and its reads. A sibling `err(lookup)` keeps
its own name.

If a helper is passed as a callback, the [shared rename planner](../oindex/#pure-callback-parameters)
checks the whole calling function for bindings of the new name. It can
reject a name used only in a separate match arm. Choose a name that
doesn't occur as a binding in that function.

For `array_get` and `array_with`, select the call with `context-position`.
A visible private function resolves to its own declaration. An indirect
call through a callback parameter gives `no_symbol`. A native array
operation gives `unresolved_reference`, even when a local array has the
same name. Renaming a helper to either name gives `rename_conflict` if
the helper would take over an existing array operation in its file.

The test guard runs the full, uncached [oproject suite](../oproject/#tests)
with separate source files. Give the project at least one shared test.
A `private fn test_*` is a helper and stays out of `context.tests`.
Projects using these names need an `oproject` that excludes private
helpers from discovery and baselines. Older runners may try to call one
from the generated entry point and fail at stage `baseline` or `test`.

## Model replay on Linux

A [replay token](../../models/README.md#keep-replays-compatible-across-fixes)
includes the model name and revision. The application image omits the
model runner, so identical images can hide a broken replay. Both `rename`
and `rename-position` refuse to change a model name with
`detail.error.code == "model_identity"` at stage `rename`.

To rename a hook, select the function name in a field such as `step update;`
with `context-position` and use the same coordinates for `rename-position`.
This also works for a private hook named `revision`. The numeric field
`revision 2;` stays intact. After applying the patch, use `oil model` and
`--replay` to check a saved schedule separately from the application tests.

## What a successful patch establishes

The driver prepares two private copies. It regenerates the candidate lock,
runs the original tests and runs the candidate with the original report as
its [baseline](../oproject/). Both full suites must pass with exactly the
same test names and project-relative files, including tests outside
`context.tests`. The baseline catches missing tests. To catch additions,
the driver checks the candidate report against the original declarations
without running the tests again. For example, exposing a private
`test_*` helper as a passing shared test stops publication at stage
`test`. Check `detail.baseline.added` for the new test. Moving a test
between files puts the original path in `detail.baseline.missing` and
the new path in `detail.baseline.added`, even if the executable is
unchanged. Matching identities cannot prove that assertions stayed
equally strong.

Each test executable gets five seconds by default. `--timeout` accepts
1 to 86,400 whole seconds. This deadline covers test execution only.

The host compiler must produce byte-identical application images. This is
deliberately restrictive for refactoring. Changes in application behavior
need a separate workflow. The driver rechecks the input before publishing
one unified diff, including `Oil.lock`, at a new path. Use a patch path
outside the project. The parent directory must exist and support hard
links. Recheck the snapshot before applying if another writer may have
changed the project. There is no lock on your checkout.

Exit zero at stage `publish` returns `imageSha256`, `patchSha256` and both
test reports in `before` and `after`. Exit 2 reports a failing `stage`,
`message` and, when available, nested `detail`. Stale snapshots, conflicting
renames, empty edits, test renames, failed checks or a changed image prevent
publication. No other OS or CPU is tested by an edit.

The Bash driver uses local system file utilities, `diff`, SHA-256 and the
checked-in Oil seed. Oil implements the analysis and edit planning. Use a
trusted project and toolchain. The driver executes compiled tests and
provides no OS sandbox. The indexer accepts at most 2 MiB of combined
source and 524,288 tokens. Project and compiler limits also apply.

Run [verify.sh](verify.sh) with Python 3 and Git to check context selection,
apply the generated diffs to fresh copies, compare images independently
and exercise rejection paths. Set `QEMU_AARCH64` or `QEMU_X86_64` on Linux
to cross-check the helpers and run the locked private-function, array,
generic option, optional result and model replay cases with the other
architecture's compiler and executables.
