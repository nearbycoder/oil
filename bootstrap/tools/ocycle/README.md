# Find a recursive call across Oil files

`ocycle` reads a [detailed compiler trace](../../tests/cycle-trace/) and
checks every reference and definition against the supplied sources. It
shows the closing reference, an excerpt, the path back to its caller,
other sites in the same cycle group and a route from `main`. The
freestanding Oil executable reads files and stdin. It never changes files,
runs the project or proposes edits.

Start with **the closing reference**. The compiler reports the first
cycle it encounters. The wrong dependency can be anywhere along that
path. Check the intended behavior of both endpoints before deciding what
to change. A callback or deferred handler can introduce a dependency
even when its body never runs.

## Worked example with imports

Run these Bash blocks in order from the repository root on Linux x64 or
ARM64. The first builds a local compiler from [oil.oil](../../oil.oil)
and the tool in a new temporary directory.

```bash
set -eu
work=$(mktemp -d)
case "$(uname -m)" in
    x86_64) cpu=linux-x64 ;;
    aarch64) cpu=linux-arm64 ;;
esac
dir=bootstrap/tools/ocycle
oil="$work/oil"
tool="$work/ocycle"
"bootstrap/seeds/oil-$cpu" build bootstrap/oil.oil -o "$oil" --target "$cpu"
OIL_SEED="$oil" "$dir/build.sh" "$tool"
```

[The invoice program](examples/invoice/main.oil) imports `totals` and
`fees`. Give the compiler its entry file. Give `ocycle` the entry file and
both imports in load order. Save a snapshot **before** checking. The
expected checker failure has exit status 2 and writes JSON to stdout.

```bash
invoice="$dir/examples/invoice"
files=("$invoice"/{main,totals,fees}.oil)
sha=$("$tool" snapshot "${files[@]}")
"$oil" check --json --detail "$invoice/main.oil" > "$work/invoice.json" || test "$?" = 2
"$tool" context "$sha" "${files[@]}" < "$work/invoice.json"
```

These fields from the response show the two edges in the cycle.

```json
{
  "cycleLength": 2,
  "backEdge": {"caller":"shipping","callee":"invoice","callerId":3,"calleeId":2,"kind":"call","file":2,"byte":119,"endByte":126,"line":3,"column":8},
  "excerpt": {"byte":112,"text":"    if invoice(count, price) >= 100 { 0 } else { 7 }"},
  "path": [{"caller":"invoice","callee":"shipping","callerId":2,"calleeId":3,"kind":"call","file":1,"byte":156,"endByte":164,"line":6,"column":38}]
}
```

The first call from `main` to `invoice` appears separately in `fromMain`.
[The invoice calculation](examples/invoice/totals.oil) adds shipping to
the merchandise subtotal. [The shipping rule](examples/invoice/fees.oil)
checks whether **merchandise alone** costs at least 100. Asking for the
final invoice inside that rule creates the back edge. Use the existing
`subtotal` calculation there. Keep the charge, the threshold and both
branches. Verify on a private copy.

```bash
mkdir "$work/invoice"
cp "$invoice"/{main,totals}.oil "$work/invoice/"
sed 's/if invoice(/if subtotal(/' "$invoice/fees.oil" > "$work/invoice/fees.oil"
"$oil" check --json --detail "$work/invoice/main.oil"
"$oil" build --strict-borrows --must-use "$work/invoice/main.oil" -o "$work/bill"
"$work/bill"
```

The three lines are `106`, `100` and `105`. A subtotal of 99 incurs a
charge of 7. Shipping is free at and above 100. The example uses wrapping
arithmetic on small inputs.

## Worked example with a named callback

[The second program](examples/callback/app.oil) has two explicit sources.
[The helper](examples/callback/steps.oil) applies a pure step twice. Its
signature tells the indexer which argument is a callback.

```bash
callback="$dir/examples/callback"
files=("$callback"/{app,steps}.oil)
sha=$("$tool" snapshot "${files[@]}")
"$oil" check --json --detail "${files[@]}" > "$work/callback.json" || test "$?" = 2
"$tool" context "$sha" "${files[@]}" < "$work/callback.json"
```

`backEdge` has kind `callback`. It selects the bare name `quadruple` at
line 7, byte column 11 of `app.oil`, inside `twice(quadruple, n)`.
The dependency goes from `quadruple` to itself, so `cycleLength` is 1 and
`path` is empty. To multiply by four, pass the existing doubling step to
`twice` and keep both applications.

```bash
sed 's/twice(quadruple,/twice(double,/' "$callback/app.oil" > "$work/app.oil"
files=("$work/app.oil" "$callback/steps.oil")
"$oil" check --json --detail "${files[@]}"
"$oil" build --strict-borrows --must-use "${files[@]}" -o "$work/scale"
"$work/scale"
```

The output is `28` followed by `0`, for inputs 7 and 0.

## Using the result in an agent

```text
ocycle snapshot [--] FILE...
ocycle context SHA256 [--offset N] [--limit N] [--] FILE... < report.json
```

1. Use stable regular files. List explicit inputs in compiler order,
   then imported siblings once each in discovery order. Preserve exact
   path spellings. The tool checks that sibling imports are listed and
   opens only argv paths. A path in JSON cannot authorize a read.
2. Keep the snapshot with the original report. The lowercase SHA-256
   covers each path, NUL, file contents and NUL in order, as in
   [osession](../osession/). The compiler report carries no digest.
   Taking a fresh snapshot of changed files cannot establish the age of
   an old report. There is no filesystem lock or report authentication.
3. Require exit 0 and `ok: true` from `context`. It accepts one
   `oil.check.v1` failure with one `call.cycle` diagnostic. It checks
   the primary edge against the last edge, the closed chain with distinct
   callers, each edge's kind and owning function, and all six location
   fields at both sites and definitions. Even edges outside the requested
   page must pass. This establishes a cycle in the supplied graph. It
   does not replay the compiler's traversal or type-check the program.
4. Recheck the complete project and run its behavior tests after an
   edit. A second cycle or a different diagnostic can surface next.

A successful context is one `oil.cycle.v1` JSON line with the snapshot.

| Field | Meaning |
| --- | --- |
| `backEdge`, `excerpt` | Closing reference and its source line with up to 64 bytes on either side of the identifier. The excerpt has a file-local starting `byte` and `text`, or is null if the bytes cannot be quoted as UTF-8. |
| `cycleLength`, `path` | Total edges including the back edge, and a page of the preceding edges in compiler order. Concatenate pages, then append `backEdge` once. |
| `offset`, `nextOffset` | Zero-based index into `path` before paging and the next index or null. Reuse the same report, SHA and paths with `--offset`. The default limit is 12, allowed range 1–64. |
| `samePairSites` | All resolved sites from the closing caller to its callee, including the highlighted one, across all five dependency kinds. |
| `componentSize` | Number of mutually reachable functions in the trace's strongly connected component. It can exceed the trace length. |
| `otherSiteCount`, `otherSites` | Count and first four sites in source order inside that component outside the **entire** trace. Includes repeated calls and overlapping cycles. |
| `mainDistance`, `fromMain` | Shortest dependency distance from `main` to any trace member and up to the final four steps in traversal order. Distance is zero if `main` belongs to the trace and null if there is no such path. |
| `functions`, `files` | Definitions of displayed endpoints and the files needed for this page. Match each edge's `callerId` and `calleeId` to `functions[].id`. Match each `file` to `files[].id`. |

Use `caller` and `callee` as display names. Two files can each define a
`private fn step`. Each definition has its own `id` and includes
`"private":true`. A reference to a private function resolves in the
file containing that reference, even if a shared caller starts in a
different file. The verifier checks the callee's exact declaration
against the report and requires that declaration to own the next edge.

Function IDs are zero-based [oindex](../oindex/) declaration numbers
across all inputs, including non-function declarations. File IDs index
the original input list. Both stay stable across pages of a snapshot
and can have gaps. In the invoice example, function 1 (`subtotal`) is
absent because no displayed edge uses it.

Positions use zero-based file-local `byte` and exclusive `endByte` around
an identifier. Add the file's `start` for its combined offset, including
one byte between inputs. Lines and columns start at one and count LF
and bytes respectively. Edges have kind `call`, `callback`, `defer`,
`and_then` or `recover`. These are static dependencies in the
[oindex](../oindex/) graph. The route and site counts cover resolved
function references in the supplied files. Unresolved targets, calls
through local parameters and runtime reachability are outside that model.

## Failures and limits

On exit 2 discard any context. Tool errors have `ok: false` and
`error.code`. Source reader and structural errors retain
`oil.index.v1`. I/O failure on stdout can leave incomplete output.

* `no_cycle`, `not_cycle` and `detail_required` distinguish a successful
  check, an unrelated diagnostic (including a cyclic import) and the
  plain recursive-call diagnostic. Obtain a fresh detailed report.
* `missing_report`, `invalid_json`, `invalid_report`, `invalid_cycle`,
  `closing_mismatch`, `edge_mismatch`, `unresolved_site` and
  `location_mismatch` give no partial graph. Unknown or duplicate fields
  in a cycle report are rejected. Check `stale_snapshot`,
  `missing_import` and `duplicate_path` against the original source list.
* Source limits include 2 MiB combined, 524,288 tokens, 16,384 files,
  16,384 declarations and 8,192 nested delimiters. Paths must be unique
  UTF-8 spellings of at most 4,095 bytes, 524,288 bytes total including
  terminators. Final symlinks are rejected. Trace strings are limited to
  4,096 decoded bytes. The indexer can reject source accepted by the
  compiler, for example an enum payload record supplied too late.
* Reports have an 8 MiB ceiling and 16 levels of JSON nesting. Source
  tokens and JSON share memory. For `T` source tokens, `B` report bytes
  and `J` JSON tokens (keys and values), require
  `5*(T+1) + ceil(B/8) + 10 + 6*J <= 2700000`. A large compiler trace
  can exceed this budget (`report_limit`). Paging only reduces output.
  The reply limit is 65,536 bytes including LF. Try a smaller page on
  `response_limit`.

## Verification

Run [verify.sh](verify.sh) with Bash and Python 3 on Linux. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to execute both targets.
The suite builds local stages and validates both ELF images. With an
emulator it compares builds across compilers and checks output bytes
across CPUs. It tests the examples on private copies, all five edge
kinds, same-named private helpers, swapped definitions, nested imports,
split declarations, invalid and stale reports,
byte positions, independently computed reachability, the full source
limits and an 8,192-edge trace.
