# Pin an Oil package interface

`ointerface` exports a versioned JSON contract from Oil source and checks
it against a consumer's saved copy before emitting compilable source. The
Linux executable is written in Oil. It runs offline, starts no subprocesses
and writes only to stdout and stderr. The [build script](build.sh) uses
Bash and awk to select shared Oil code from [oindex](../oindex/),
[ovis](../ovis/), [olint](../olint/) and [odoc](../odoc/). Use the 0.4
Linux checkout to check, build and run the examples.

## Build two independent consumers

Run in Bash at the repository root on Linux x64. On ARM64 change the
seed path to `bootstrap/seeds/oil-linux-arm64`.

```bash
set -euo pipefail
dir=bootstrap/tools/ointerface
demo="$dir/example"
oil=bootstrap/seeds/oil-linux-x64
work=$(mktemp -d)
tool="$work/ointerface"
"$dir/build.sh" "$tool"
"$tool" emit transit.core "$demo/core.oil" > "$work/candidate.oi"
cmp "$work/candidate.oi" "$demo/core.oi"
"$tool" check transit.core "$demo/core.oil" "$demo/core.oi"

for app in display status; do
    pair=(transit.core "$demo/core.oil" "$demo/core.oi" transit.cli "$demo/$app.oil")
    files=("$work/$app-core.oil" "$work/$app-cli.oil")
    "$tool" lower provider "${pair[@]}" > "${files[0]}"
    "$tool" lower consumer "${pair[@]}" > "${files[1]}"
    "$oil" check --json --all --must-use --strict-borrows "${files[@]}"
    "$oil" build --must-use --strict-borrows "${files[@]}" -o "$work/$app"
    "$work/$app"
done
```

The [provider](example/core.oil) exports `Route<T>` and three functions.
Its internal `State` stores an integer. The [display](example/display.oil)
consumer has its own boolean `State` and prints `42` then `0`. The
[status](example/status.oil) consumer uses a generic `State<bytes>` and
prints `unset` then `8`. Both clients have an independent `main` and define
their own `private fn adjust`. Each build links one consumer to the same
provider in source form.

Try adding an effect in a temporary copy. The check exits 1 and reports
`interface_mismatch` at `transit.core::show_route`. Both consumers reject
the edit, including the one that never calls this function.

```bash
sed 's/needs { stdout }/needs { stdout, clock }/' "$demo/core.oil" > "$work/changed.oil"
"$tool" check transit.core "$work/changed.oil" "$demo/core.oi"
```

Keep an approved pin in the consumer's inputs. Generate a new candidate
separately and review the changes before replacing the pin. Use one
immutable source snapshot for both lowering commands. The tool reads the
files again on each invocation. Keep the two emitted files separate and
in provider-first order, including when building for a different target.

## Identity, visibility and layout

* Supply a case-sensitive package ID of 1–64 ASCII bytes, made of one or
  more Oil identifiers separated by dots. Each input is one file and one
  package. The two IDs in a pair must differ. The consumer imports all
  public declarations of the provider by their ordinary Oil names.
* Use a header line `// ovis export NAME` per public declaration or use
  Oil's `export fn` for a native export. Unlisted names stay private.
  A `private fn` cannot be exported. A public signature may refer only
  to public declarations, including constants in bounds or initializers.
  The consumer may reuse a provider's private names. Redeclaring an
  imported public name is ambiguous and fails.
* Lowering prefixes declarations and resolved references with `OiP`, the
  lowercase hex bytes of the package ID and an underscore. This includes
  native export symbols. The consumer's `main` keeps its spelling. Source
  identifiers starting with `OiP` are reserved. Fields, variant names,
  literal text, comments, type parameters and local bindings keep their names.
  Calls in interpolated expressions and `on_exit` statements receive the
  same package prefix as ordinary calls. A direct template call to
  the native `format` operation keeps its spelling even when the consumer
  defines a function named `format`. Generated source is for the compiler. Header comments still refer to the
  original source names.
* The [saved contract](example/core.oi) is one compact LF-terminated
  `oil.interface.v1` JSON object. It carries `package`, `wordBytes` (8)
  and `declarations` sorted by ASCII name. Each row has a stable
  `package::name` ID, a `kind` and ordered `typeParameters`. Types and
  constant expressions use compact source tokens with qualified references.
  A function records positional parameter types including `borrow`, the
  return type, sorted declared effects and `nativeExport: true` for
  `export fn`. A constant records its type and initializer.
* Records give the total word count and each field's name, type,
  zero-based word offset and width in declaration order. Scalar fields
  take one word, options take two, and fixed arrays repeat the element
  width. Enums record zero-based tags in declaration order and payload
  widths. A bare tag has `"type":null` and `"words":0`. A concrete enum
  takes one tag word plus the larger of one word or its widest payload.
  A generic enum template and each variant carrying a type parameter
  have `"words":null`. Their widths depend on the concrete arguments.
  Fixed payloads still have numeric widths. The checker validates record
  widths in each specialization used in a result.
  Offsets describe the logical value. Target-specific register placement,
  padding and calling conventions belong to the compiler.
* The check requires exact canonical bytes. It rejects unknown versions,
  truncated or extended pins, different package IDs, public additions or
  removals, field reordering and any declared effect change. Changes to
  comments, function bodies, parameter names, private declarations,
  declaration order or effect order leave the pin stable. The checker
  never trusts a type, effect or layout supplied by the pin.

## Results and limits

| Exit | Meaning |
|---|---|
| 0 | `emit` wrote a contract, `check` wrote an `oil.interface.check.v1` success report, or `lower` wrote the selected file. |
| 1 | Contract mismatch. `check` reports the first different zero-based byte, both lengths and the current declaration ID when available. `lower` diagnoses the mismatch on stderr and emits no source. |
| 2 | Usage, input, visibility, layout, output or other structural error. Source diagnostics give the package, one-based line and UTF-8 byte column, and zero-based file byte. |

Each package must be self-contained apart from the one explicit dependency.
Sibling `use` and model declarations are unsupported. The shared scanner
allows 2 MiB of source including the separating LF, 524,288 tokens and
16,384 declarations. A contract fits in 65,536 bytes. Each lowered file
fits in 3,894,304 bytes. The target compiler has its own combined limits.
Keep the compiler, target, flags and source lock with a build. A contract
alone cannot attest to implementation bytes or body effects. Always
check and build the emitted program on the intended compiler. Diagnostics
from that compiler refer to the emitted files.

## Verification

Run `bootstrap/tools/ointerface/verify.sh` from the root. It builds and
checks both Linux ELF targets and runs on the host. Set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to run both targets, compare both
seeds' images and check identical command responses. Bash and Python 3
drive the tests. They exercise both consumers, compatible body edits,
stale pins, private references, malformed inputs, callbacks and bounds.
A missing body effect must fail the compiler even with a matching pin.

The [0.4 provider](../oindex/examples/readings/library.oil) exports
`Reading<Data, Problem>` and `summarize`. Its pin names the parameter
`transit.core::Reading<transit.core::Stop,bytes>`. The verifier checks
that the [consumer](../oindex/examples/readings/main.oil) builds with
`--checked`, prints the report and ends with `done 42` from cleanup.
Changing a bare tag into a payload variant invalidates the old pin.

The separate [0.3 provider](example/stops.oil) and [client](example/read.oil)
pass a seven-word `Route<u64>` through a typed result. The [pin](example/stops.oi)
gives the three optional stops six words starting at offset one. The default
suite checks the pin and both lowered files. To also compile and execute
this syntax, use `bootstrap/tools/ointerface/verify.sh --lang2 SEEDS_DIRECTORY`
with capable `oil-linux-x64` and `oil-linux-arm64` compilers. The expected
lines are `0`, `unset`, `42`, `error 3` and `error 9`.
