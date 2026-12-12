# Read-only Oil query sessions

`osession` reads an ordered list of Oil files once, builds the
[oindex](../oindex/) declaration and reference graph, then answers JSON
lines on stdin. The executable needs no compiler, shell, manifest or
lock at runtime. It never writes to or executes the supplied sources.

The graph covers references resolved in the supplied files. Supply all
imports explicitly in compiler order. This is structural analysis. It
does no type checking, incremental compiler checks, filesystem watching
or test execution. Start a fresh process after an edit.

## Try it

From the repository root, build to a new path with the host seed. The
build script also accepts a second argument such as `linux-arm64` for a
cross-build. Set `OIL` to an absolute compiler path to override the seed.

```sh
mkdir -p out
bootstrap/tools/osession/build.sh out/osession
out/osession --help
out/osession bootstrap/examples/project/vendor/stock/order.oil \
    bootstrap/examples/project/src/receipt.oil \
    bootstrap/examples/project/src/main.oil <<'QUERIES'
{"mode":"snapshot"}
{"mode":"impact","name":"order"}
{"mode":"impact","file":2,"line":4,"column":24}
{"mode":"deps","name":"main"}
{"mode":"effect","name":"stdout"}
{"mode":"tests"}
QUERIES
```

The two impact requests select `order`, `main` and three tests. The second
also identifies the call in `src/main.oil`. The effect query finds `main`.

## Protocol

Run `osession [--] FILE ...`. Use `--` before a leading dash in the first
path. There is no unsolicited greeting. Send one UTF-8 JSON object per
line. Read one flushed JSON line per request, in order. A final nonempty
line at EOF is processed even without LF. EOF exits 0 after all replies,
including recoverable errors. For interactive use, drain replies as you
send requests so full pipes cannot block both ends.

| Required fields | Selection |
| --- | --- |
| `"mode":"snapshot"` | Ordered `files` array, combined `bytes` including one synthetic LF between files, and `tokens` |
| `"mode":"impact"` plus selector | Root and transitive callers, including other resolved users such as type references |
| `"mode":"deps"` plus selector | Root and transitive dependencies |
| `"mode":"effect","name":"stdout"` | Functions explicitly declaring the given capability |
| `"mode":"tests"` | Shared zero-argument `test_*` functions returning `bool` with no declared effects |

To read a large result, add both `offset` (0–16,384) and `limit`
(1–128) to a query other than `snapshot`. For example, start with
`{"mode":"deps","name":"main","offset":0,"limit":64}`. Use the returned
`nextOffset` and the same selector and snapshot for each following page.
A null `nextOffset` marks the end. A starting offset past the last
match returns an empty page. Only the page's declarations and their
test names are included. `matched` and `omitted` describe the entire
query. Results keep source order, so the root may appear on a later page.
The reply byte limit still applies. Reduce `limit` and retry the same
offset if necessary. A single large declaration can exceed the limit.

For `impact` and `deps` supply exactly one selector.

| Fields | Meaning |
| --- | --- |
| `name` | A unique declaration spelling across the snapshot |
| `id` | The zero-based declaration ID from a row in this snapshot |
| `file`, `byte` | Zero-based file index and byte offset within that file |
| `file`, `line`, `column` | Zero-based file index, one-based line and byte column |

LF starts a new line. Tabs and CR each count once. Use a position on a
definition or resolved reference. Fields, constructor labels and variants
select the owning type. Type parameters select their function. A local
binding, comment or literal has no declaration link. A cursor at EOF
gives `no_symbol`. An offset past EOF gives `invalid_position`.

Two files can each define a `private fn` with the same spelling. A name
query then gives `ambiguous_name` even on a one-row page. For example,
start a session on the [private function example](../../tests/private-functions/)
in this order.

```sh
out/osession bootstrap/tests/private-functions/main.oil \
    bootstrap/tests/private-functions/right.oil \
    bootstrap/tests/private-functions/left.oil <<'QUERIES'
{"mode":"deps","file":1,"byte":67}
{"mode":"impact","id":3,"offset":0,"limit":2}
{"mode":"impact","id":3,"offset":2,"limit":2}
QUERIES
```

The callback in `right.oil` selects its own `adjust` (ID 3). The two
caller pages contain `main`, `right` and that `adjust`. For follow-up
queries, take the target ID from the row at distance zero. The cursor's
`owner` identifies the declaration containing the reference. Include the
snapshot digest when reusing an ID because edits or file reordering can
change its meaning. Private `test_*` helpers can appear along a call path
but only shared tests appear in `tests`.

Constant definitions and resolved reads select the constant. Queries
follow references in initializers, range bounds and function bodies.
For example, in the [frame protocol](../../tests/const/protocol/),
`{"mode":"deps","name":"MAX_BODY"}` selects `MAX_BODY`, `WORD`,
`CAPACITY` and `HEADER`. The rows have kind `const` and empty effects
lists. Signatures retain the type and initializer with normalized
spacing. The session does not evaluate constant expressions.

In the [checked array update](../../tests/array-set/update.oil), a
`deps` query on `revise` returns `SIZE`, `mark`, `trace` and `revise`.
The return type keeps `result<[u64; SIZE], u64>`. A cursor on `SIZE` in
a parameter, return type or local result annotation selects the constant.
Calls inside all three operands of `array_set` contribute dependencies.

The builtin itself has no source declaration. Selecting it at line 14,
byte column 20 gives `unresolved_reference`. A visible function named
`array_set` takes precedence, even if declared later. To select a private
helper, use a call or definition in its own file. A call through a
callback parameter named `array_set` gives `no_symbol`.

Signatures include [option](../../tests/option/) payloads and
[callback](../../tests/callbacks/) parameter types. In `apply(increment, 41)`,
the caller depends on both `apply` and the function `increment`. A cursor on
`increment` selects that function. Calling or forwarding the parameter
inside `apply` has no single target. Selecting the local parameter, an
option marker (`some` or `none`) or a match binding returns `no_symbol`.

A result can carry `option<u64>`, `option<bool>` or `option<bytes>` on
success with a `u64` error. Signatures keep both layers, as in
`private fn lookup() -> result<option<bytes>, u64>`. In a binding such as
`let r:result<option<bytes>,u64>=ok(some(payload()));`, a cursor on
`payload` selects the visible function. The type names give `no_symbol`
even if the file can also read constants named `bytes` or `u64`.
Replacing the initializer with `ok(none)` removes that call from the
graph. Restart the session and use the new digest after the edit.

Every mode accepts one optional `snapshot` field. All other keys and
duplicate keys are rejected, including duplicates using JSON escapes.
Every reply includes `schema` set to `oil.session.v1`, `ok` and the actual
`snapshot`. A successful reply adds `mode` and `total` declarations.
Read the file list once with `snapshot`. Subsequent queries refer to
those files by index to keep replies small.

### Snapshot guard

The digest is lowercase SHA-256 over the concatenation of
`path NUL contents NUL` for every file in order, using the exact argument
bytes and original file contents. This matches [orepair](../orepair/)
for the same paths and bytes. It differs from the compiler-checked
[oagent](../oagent/) project digest. The process reads files sequentially
without a filesystem lock. Use a stable copy during startup.

A supplied digest must match the in-memory snapshot. The process never
rereads disk to check freshness. An old process continues to answer
queries about the old bytes even after a file is replaced or removed.
A digest for the changed bytes gives `stale_snapshot` in the old process.
For example, this client checks the expected bytes before using a result.

```python
import hashlib, json, pathlib, subprocess

path = pathlib.Path("bootstrap/smoke.oil")
expected = hashlib.sha256(bytes(path) + b"\0" + path.read_bytes() + b"\0").hexdigest()
with subprocess.Popen(["out/osession", path], text=True, encoding="utf-8",
                      stdin=subprocess.PIPE, stdout=subprocess.PIPE) as session:
    for mode, name in [("impact", "cost"), ("deps", "main")]:
        query = {"mode": mode, "name": name, "snapshot": expected}
        print(json.dumps(query), file=session.stdin, flush=True)
        reply = json.loads(session.stdout.readline())
        if not reply["ok"]:
            raise RuntimeError(reply["error"])
        print([row["signature"] for row in reply["declarations"]])
```

### Context and limits

All selections except `snapshot` include `matched`, `omitted`, a source-order
`declarations` array and the selected test names in `tests`. Each row has
an `id` valid within this snapshot, `name`, `kind`, `file`, half-open
file-local byte range `[start,end)`, normalized `signature` and declared
`effects`. A filter with no results succeeds with empty arrays.

Graph queries also include `root` and a shortest-edge `distance` on each
row. Only the root at distance zero includes `source`, limited to 4,096
bytes at a UTF-8 boundary. Check `sourceOmittedBytes` for truncation.
Invalid UTF-8 bytes in source excerpts or displayed paths become U+FFFD.
Position queries add the [indexer's cursor](../oindex/#choosing-a-query)
with the owner ID, spelling, kind and location. The context fields match
[one-shot ocontext](../oagent/native-context.md).

| Resource | Limit |
| --- | --- |
| Files | 16,384, with at most 4,096 bytes per path and 524,288 bytes across paths including one NUL each |
| Combined source | 2,097,152 bytes including separators, no embedded NUL |
| Index | 524,288 tokens, 16,384 declarations, 8,192 levels of nesting and the remaining oindex parser limits |
| Request | 4,096 bytes excluding LF, including any CR, 32 JSON tokens counting keys, 4 container levels |
| Name or capability | 1–256 decoded ASCII bytes matching `[A-Za-z_][A-Za-z_0-9]*` |
| Coordinate or declaration ID | Unsigned JSON integer of up to seven digits, without decimal point or exponent |
| Reply | 65,536 bytes including LF, even for the file list |

The process reuses fixed workspace for requests, traversal marks and
replies. It drains an overlong request through LF and discards a reply
that would exceed capacity before publishing any part of it. Neither
case consumes a later request. There is no cumulative request quota.

On a recoverable error, `ok` is false and `error.code` explains the failure.

| Code | Meaning |
| --- | --- |
| `request_limit`, `response_limit` | Request or reply too long |
| `invalid_json` | Malformed or empty JSON line, invalid UTF-8, too many tokens or too much nesting |
| `invalid_request`, `invalid_name` | Unsupported mode, invalid field set or invalid identifier |
| `invalid_snapshot`, `stale_snapshot` | Malformed digest or well-formed digest for different input |
| `invalid_position`, `no_symbol`, `unresolved_reference` | Invalid coordinate, unlinked text or missing target such as a builtin |
| `missing_root`, `ambiguous_name` | No declaration for this name or ID, or several declarations with the requested name |
| `cross_file_declaration` | Selected declaration spans more than one file |

Bad CLI arguments, input file errors and index failures exit 2 before
serving queries. Inspect `error.code` in the single startup diagnostic
(`oil.session.v1` or `oil.index.v1`, without a digest). A stream I/O
failure is fatal.

## Verification and timing

Run [verify.sh](verify.sh) with Python 3. On Linux set `QEMU_AARCH64` or
`QEMU_X86_64` to also execute the other target. Tests compare mixed
requests with independent one-shot runs, verify digests, modify and
remove a live input, alternate caller pages for same-named private helpers,
check recovery after malformed and oversized records, and return over
8 MiB of source excerpts on the native host.

```sh
bootstrap/tools/osession/verify.sh --bench
```

[The benchmark](benchmark.py) checks every response against both a fresh
session and `ocontext`. Local Linux x64 measurements on an AMD Ryzen AI
MAX+ 395 used the checked-in seed. Times are median **milliseconds per
16 queries** over 11 trials after one warmup, with the OS file cache warm.

| Input | 16 one-shot ocontext runs | 16 fresh osession runs | 1 session including startup | 16 warm round trips |
| --- | ---: | ---: | ---: | ---: |
| Counter project, 1,231 bytes | 3.697 | 3.383 | 0.614 | 0.401 |
| Compiler, 242,041 bytes | 108.149 | 175.903 | 15.733 | 5.133 |

Each trial repeats four name and position queries four times. Fresh
runs measure process launch through the full reply. Session startup
includes launch, file reads, hashing, indexing and one `snapshot` round
trip. Warm timings start after that reply and include writing each guarded
request and reading its entire response before sending the next. Timing
excludes builds, JSON comparison and process teardown. The compiler
workload returned 268,208 bytes per trial. A fresh session pays for a
digest on every launch. Reuse amortizes that work and the parse.
