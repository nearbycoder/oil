# Shared project context

`ocontext03` serves a locked Oil application to editors and headless agents.
It checks a private copy with [oagent](../oagent/), then runs one
[Oil collector](collect.oil) using [osession](../osession/) and
[oindex](../oindex/) on the same ordered paths. Subsequent queries use the
captured bytes in memory. The driver never builds or executes the application
or writes into the project. Reopen after edits.

Use Python 3.8+, Bash and the checkout tools on Linux x64, Linux ARM64 or
Apple silicon. Run from the repository root. Each input line is a separate
query. This example selects the same declaration by package and by cursor.

```sh
bootstrap/tools/ocontext03/ocontext03 bootstrap/examples/project <<'QUERIES'
{"mode":"impact","name":"stock::order"}
{"mode":"impact","file":2,"line":4,"column":24}
{"mode":"refs","name":"Receipt","sampleBytes":0}
{"mode":"deps","name":"main","budget":1024}
QUERIES
```

## Shared client

```python
import sys
sys.path.insert(0, "bootstrap/tools/ocontext03")
from context03 import Context, ContextError, read_pages

ctx = Context("bootstrap/examples/project")
before = ctx.before
query = dict(mode="impact", name="stock::order", snapshot=before["snapshot"])
agent = ctx.query(query)
editor = ctx.query(dict(mode="impact", file=2, line=4, column=24))
assert agent == editor == read_pages(ctx.page, dict(query, budget=512))
print([test["name"] for test in agent["tests"]])
for sample in agent["samples"]:
    file = ctx.sources[sample["file"]]
    assert file[sample["start"]:sample["end"]] == sample["source"].encode()
```

`ctx.before` is the State from `otransaction describe PROJECT`. Supply it as
`Context(project, before=state)` to require an exact match on reopen. The
collector produces the same state independently so this also works on a
0.2 checkout without the transaction driver. `ctx.sources` is a tuple of
original file bytes in State order. Each query returns independent values.

`snapshot` is the checked oagent hash. Include it when reusing an ID or
location. It binds the compiler, agent helpers and locked inputs.
`sessionSnapshot` is osession's digest over ordered relative paths and source
bytes. Use this second hash with osession. The two hashes are distinct.

### Selection

| Mode | Arguments | Selection |
| --- | --- | --- |
| `refs` | One selector | Root declaration and every resolved site targeting it, including fields and variants. Includes test identities of direct test callers. |
| `impact` | One selector | Root and transitive users, including affected tests |
| `deps` | One selector | Root and transitive dependencies |
| `effect` | Capability `name` | Functions explicitly declaring that capability |
| `tests` | None | Shared zero-argument, effect-free `test_*` functions returning `bool` |
| `all` | None | Entire declaration and reference index, including every file and test |

Choose `name`, `id`, `file` with `byte`, or `file` with `line` and `column`.
A shared symbol has a qualified name such as `stock::Order`. The package
component comes directly from [opack](../opack/). A private function also
carries its relative path, as in `tiles::src/left.oil::edge`. A bare
`edge` is ambiguous in the [tiles project](../../examples/tiles/).
A position must hit a declaration name or a linked identifier. A field,
variant or type parameter selects the owning declaration. Parameter values,
local bindings, comments and literals have no project symbol.

### Full result and source map

`query` and `read_pages` return `oil.project.context.v1` with `ok`, `mode`,
`target`, both snapshot hashes, `root` (ID or null) and five arrays. All
IDs, file indices and offsets are zero-based and snapshot-local. Lines and
UTF-8 byte columns start at one. LF starts a line. Tabs and CR each occupy
one byte. All byte ranges are half-open and local to a single source file.

* `files` maps each selected `file` index to `path` and `package`. Look up by
  index value, since unused files can be omitted.
* `declarations` preserves the transaction rows and adds `qualified`,
  `package`, `bodyStart`, `distance`, the name's `location` and structured
  oindex details such as `parameters`, `returns`, `fields`, `typeParameters`
  or `variants`. A location contains `file`, `byte`, `endByte`, `line` and
  `column`. Slice the original bytes at `[start,end)` for the complete
  declaration. The normalized `signature` omits body text and comments.
* `references` gives the identifier's spelling, kind, byte span, line and
  column along with the `owner` and `target` IDs. Direct calls also have a
  file-local `callEnd` and ordered `arguments` spans, including labels.
  Graph queries retain the edges between selected declarations. Follow
  owner-to-target edges to inspect a capability path. `distance` counts
  shortest edges from the root in the requested direction. Other modes
  use distance zero.
* `tests` contains `{file,name}` pairs in discovery order. Here `file` is
  the relative path string used by [oproject](../oproject/).
* `samples` contains only the root's original source prefix. Set
  `sampleBytes` to 0 to omit it, or up to 2,097,152 to request more than
  the default 256 bytes. Truncation preserves whole UTF-8 characters.
  `start` and `end` delimit exactly the returned bytes. Add `omittedBytes`
  to `end` to recover the declaration end.

The parser and reference limits are those of osession, including 2 MiB
combined input. Type information describes annotations. Effects come from
declared `needs` lists. The tool requires a UTF-8, compiler-accepted locked
project with `main`. It does not index unsaved drafts or infer runtime
dispatch. Package qualification identifies a symbol inside this project.
The manifest and compiler still control which names are legal and visible.

## Pagination

`ctx.page(request)` and the CLI use `oil.project.context.page.v1`. Each
successful line, including JSON escapes, metadata, continuation and LF,
fits `budget` (1–65,536, default 4,096). The default counts one unit per
UTF-8 byte, a conservative upper bound for byte-based BPE tokenizers.
For a particular tokenizer pass a text-to-integer function, for example
`Context(project, token_count=lambda text: len(enc.encode_ordinary(text)))`.
Use `context03.encode(page) + "\n"` for exactly the measured serialization.
Budget applies per reply. The client still pays for every page it reads.

Read `next` from the reply. If non-null, send it as `cursor` with the original
query. Only `budget` may change. The opaque continuation binds the query,
snapshot, row and position within a split row. The first page includes
`mode`, `root`, `target` and `sessionSnapshot`. Every page includes `snapshot`.
`read_pages(fetch, request)` handles the protocol with any synchronous
request-to-reply function.

Rows are emitted in group order and source order. The first item in each
row is the group name. The remaining items follow this table.

| Group | Values in order |
| --- | --- |
| `files` | file, path, package |
| `declarations` | id, file, start, end, bodyStart, distance, kind, name, signature, effects, location, typed details object |
| `tests` | file path, name |
| `samples` | id, file, start, end, source, omittedBytes |
| `references` | owner, target, file, start, end, line, column, kind, name, then callEnd and arguments when present |

Compact declaration and member locations are `[byte,endByte,line,column]`
in the declaration's file. A row larger than a page arrives as a sequence
of `fragment` strings. Concatenate their decoded values through
`more:false`, then parse that JSON row once. No bytes are discarded.
A normal page has a `rows` array.

Startup errors exit 2. Request errors return `ok:false` with `error.code`
and leave the session usable. The Python API raises `ContextError` with
the same `code`. Increase the budget on `budget_too_small`. Restart from
the first page on `invalid_cursor` and reopen changed projects on
`stale_snapshot`. Duplicate keys, mixed selectors, invalid coordinates
and input lines over 4,096 bytes are refused.

## Verification and reply cost

```sh
bootstrap/tools/ocontext03/verify.sh
python3 -IB bootstrap/tools/ocontext03/measure.py
# Optional, with tiktoken 0.14.0 and its encoding table already cached
python3 -IB bootstrap/tools/ocontext03/measure.py --encoding o200k_base --budget 1024
```

Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on ARM64 to compare the
two Linux collectors byte for byte. Project tests run on the host.
If the transaction driver is present, the verifier compares all five
States with `describe`. Use `OTRANSACTION` to point to a separate checkout.
The verifier also checks every example root against osession, resolved
sites against oindex, test identities against oproject and full CLI page
reassembly against the Python client. Generated cases cover UTF-8 with
tabs and CRLF, an oversized escaped sample, private helpers, stale
positions, moved tests, a weakened test body and 256 test callers.

The following run used the v0.2.0 Linux x64 seed
`fd403784d217ab00fcf4ed60a5c6856694eb61b95d876a1178a4286945b2bc0e`
on the locked examples at `d1b30a3f`. The collector was checked and built
with `--must-use --strict-borrows`. Oagent used `check --json`.
Costs are `o200k_base` tokens at 1,024 per page. Each query was reconstructed
and checked twice for identical reply bytes. The script reports snapshot,
lock and output hashes, page totals and bytes. It also supports `cl100k_base`.

| Project and selector | All source files | Transaction State | All index pages | Impact pages | Reference pages |
| --- | ---: | ---: | ---: | ---: | ---: |
| project · `stock::order` | 320 | 694 | 1,557 | 697 | 485 |
| tiles · `tiles::src/left.oil::edge` | 349 | 806 | 1,339 | 1,137 | 284 |
| frames · `decode` | 776 | 792 | 2,338 | 400 | 343 |
| inventory · `collect` | 1,035 | 1,036 | 4,416 | 776 | 488 |
| events · `on_click` | 1,174 | 1,097 | 4,837 | 1,653 | 699 |

Source cost sums the original files encoded separately. State is one
compact JSON line. The other columns sum complete response lines,
excluding requests. The index includes detailed types and reference sites
absent from State. All five reference queries fit one page. The smallest
project's reference reply and three impact queries cost more than their
raw sources. Use `refs` for direct uses and `impact` when transitive
consumers matter. These are reply costs on fixed examples. A study of
task completion would also need prompts, retries and outcomes.
