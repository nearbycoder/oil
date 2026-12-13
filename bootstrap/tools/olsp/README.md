# olsp

A small language server for freestanding Oil. It reads LSP messages on
stdin and sends replies on stdout. Each open document is indexed separately
in memory. The standalone executable needs only the Linux kernel. It
never runs the code being edited. The optional diagnostic mode connects
to one private Unix stream. Neither mode opens document paths.

## Build and try it

From the repository root on Linux x64 or ARM64, choose a new output path.
Configure the editor to launch the resulting executable over stdio without
arguments. The optional second build argument is `linux-x64` or `linux-arm64`.

```bash
d=$(mktemp -d)
bootstrap/tools/olsp/build.sh "$d/olsp"
```

This Bash session asks for the definition of `cost` at its call site.
The definition covers characters 3 through 6 on line 0.

```bash
olsp_frame() {
    local LC_ALL=C
    printf 'Content-Length: %s\r\n\r\n%s' "${#1}" "$1"
}
{
    olsp_frame '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"capabilities":{}}}'
    olsp_frame '{"jsonrpc":"2.0","method":"initialized","params":{}}'
    olsp_frame '{"jsonrpc":"2.0","method":"textDocument/didOpen","params":{"textDocument":{"uri":"untitled:a","version":1,"languageId":"oil","text":"fn cost()->u64{7}\nfn total()->u64{cost()}"}}}'
    olsp_frame '{"jsonrpc":"2.0","id":2,"method":"textDocument/definition","params":{"textDocument":{"uri":"untitled:a"},"position":{"line":1,"character":17}}}'
    olsp_frame '{"jsonrpc":"2.0","id":3,"method":"shutdown"}'
    olsp_frame '{"jsonrpc":"2.0","method":"exit"}'
} | "$d/olsp"
```

## Optional diagnostics

To check a complete single-file program after each accepted edit, build
the companion checker and start both executables with the Bash launcher.
Use a persistent installation directory for editor configuration.

```bash
d=$(mktemp -d)
bootstrap/tools/olsp/build.sh "$d/olsp"
bootstrap/tools/olsp/build-checker.sh "$d/checker"
bootstrap/tools/olsp/checked.sh "$d/olsp" "$d/checker"
```

Configure the editor's command as the absolute path to `checked.sh` with
the two executable paths as arguments. The launcher creates a private
directory in `/tmp`, starts the checker, waits for its readiness line and
starts `olsp --check SOCKET`. The checker accepts one connection and
removes its socket name. Only the language server speaks to the editor.
Running `olsp` alone preserves navigation without checking.

The launcher uses ordinary checking by default. To enable the native
[strict borrow checks](../../tests/field-spans/) for every document in
the session, append `--strict-borrows` to the launcher's arguments.
Use [`--checked`](../../tests/helper-lifetimes/) for strict borrows,
discarded results and tracked writes that may overlap a live loan.

```bash
bootstrap/tools/olsp/checked.sh "$d/olsp" "$d/checker" --strict-borrows
```

For example, after `let row=Pair(b:packed_slice(22,4),..old);` and
`borrow v=row.b;`, strict checking highlights `packed_set(23,1)` with
`write overlaps borrowed slice`. Changing the destination to byte 26
clears that diagnostic. Unknown spans can still escape detection.
Both optional modes recheck the whole buffer on each edit. The launcher
accepts no other flags, including `--must-use`. Keep the option on the
launcher. The server still takes only `--check SOCKET`, and standalone
`ocheck [--stats] [--checked] [LABEL]` treats a lone `--strict-borrows` as a label.

* After a valid `didOpen` or full `didChange`, the server sends
  `textDocument/publishDiagnostics` with the original URI and the accepted
  version when supplied. A stale or invalid change produces no notification.
  Success and `didClose` each send an empty list to clear earlier problems.
* The first [ocheck](../ocheck/) error supplies the code and message.
  The checker receives the exact decoded text, including line endings.
  The server converts byte offsets to the negotiated position encoding.
  Ordinary errors cover one Unicode scalar, or an empty position at a
  line break or EOF.
* The checker accepts [native fixed arrays](../../tests/native-arrays/)
  of one through eight `u64` elements directly. For example, `[7][1]`
  highlights the index `1`. A negative length such as `[u64;-1]` highlights
  the minus sign because lengths require unsigned constant expressions.
  A [checked read](../../tests/array-get/) such as `array_get([7], 1)`
  is valid and returns `err(1)` at runtime. Omitting the index in
  `array_get([7])` highlights the closing parenthesis.
* A [checked update](../../tests/array-set/) such as `array_set([7], 1, 42)`
  has type `result<[u64;1],u64>` and returns `err(1)` at runtime. Even on
  a miss the checker validates the replacement. In `array_set([7], 1)`
  it highlights the closing parenthesis. Updates support one through
  seven elements because the result tag takes one of eight words.
* A result can have an [optional success](../../tests/result-options/)
  of type `option<u64>`, `option<bool>` or `option<bytes>` with a `u64`
  error. In `let r:result<option<bool>,u64>=lookup();`, hover on
  `lookup` to see its signature. A binding such as `let item=try r;`
  extracts the whole option. Match `some` and `none` on `item`.
* Recursive calls use the compiler's [detailed cycle diagnostic](../../tests/cycle-trace/).
  The `call.cycle` range covers the entire name at the closing reference.
  Clients that set `capabilities.textDocument.publishDiagnostics.relatedInformation`
  to `true` also receive a `relatedInformation` entry for each edge, in
  compiler order, including the closing edge. Each entry points to the
  reference in the submitted URI and names the caller, callee and kind
  (`call`, `callback`, `defer`, `and_then` or `recover`). Cycles longer
  than 64 edges keep the primary diagnostic and omit the list.
* Each check requires a complete program with `main`. Imports, models and
  multi-file projects are outside the checker protocol. Incomplete library
  buffers can therefore report missing names or a missing entry point.
  Use the standalone server for navigation in those buffers.
* The checker accepts up to 65,536 UTF-8 bytes per snapshot. Larger texts
  and documents that exceed the server's storage budget get a
  `source_limit` warning. A smaller edit resumes checking. Navigation has
  its own limits below.
* Checks are synchronous. The server allows five seconds per exchange.
  A timeout, disconnect or invalid reply retires the connection. Subsequent
  edits receive a `checker_unavailable` warning and navigation continues.
  Restart the launcher to reconnect.

For example, this program highlights the call to `first` on the last
line. The two related messages are `first -> second (call)` and
`second -> first (call)`. The call from `main` only leads into the cycle.

```oil
fn main()->unit{first()}
fn first()->unit{second()}
fn second()->unit{first()}
```

## Editor behavior

* `initialize` selects the first supported entry in
  `capabilities.general.positionEncodings` (`utf-8`, `utf-16` or `utf-32`),
  defaulting to UTF-16. It advertises that encoding, open/close
  notifications, full synchronization, document symbols, hover and
  definition. Send it once. The server accepts requests immediately
  after replying.
* `textDocument/didOpen`, `textDocument/didChange` and
  `textDocument/didClose` manage snapshots by exact decoded URI. A full
  change list must contain one or more objects with string `text` and no
  `range` or `rangeLength`. All changes are checked before the last one
  replaces the text. Invalid updates and changes to unopened documents
  are ignored. When both versions are present, the new one must increase.
  Reopening the URI starts a fresh snapshot.
* `textDocument/documentSymbol` returns a `DocumentSymbol[]` in source
  order, with declaration ranges, name selections and children for record
  fields and enum variants. Functions, models, records, enums and constants
  use symbol kinds 12, 2, 23, 10 and 14 respectively.
* `textDocument/definition` returns a single `Location` on the defining
  name. `textDocument/hover` returns the owning declaration's signature
  as plaintext and highlights the name at the cursor. Both use exact
  [oindex](../oindex/) sites such as calls, callback arguments, constant
  reads, resolved types, type parameters on functions, records and enums,
  fields and variants. Both `Reading<Stop, bytes>::Found` and `Reading.Found`
  navigate to the same variant. A bare tag's child range covers its name.
  References inside interpolated expressions and the callee in
  `on_exit finish(n);` support navigation. Literal text, the cleanup marker
  and the native template form of `format` have no definition.
  Positions are zero-based, count code units in
  the selected encoding and treat CRLF, CR and LF as line breaks.
  Ends are exclusive. Unresolved names, ordinary local variables, comments,
  spaces, positions inside a scalar and positions past the line return `null`.
* `shutdown` responds with `null`. The `exit` notification exits 0 after
  shutdown or 1 otherwise. EOF between frames exits 0.

For example, in the following document, requesting a definition at either
use of `LIMIT` jumps to its name on line 0. Hovering over `read` in the
last line shows the signature including its `option<u64>` return type.

```oil
const LIMIT: u64 = 8;
fn read(x: u64[0..=LIMIT]) -> option<u64> { some(x) }
fn read_limit() -> option<u64> { read(LIMIT) }
```

Queries return `null` for a missing document or a structural parse failure.
The next full edit can restore navigation. A valid empty file has an empty
symbol list. Navigation uses the [indexer's grammar](../oindex/#scope-and-verification)
and skips imports. There is no cross-document resolution, project loading,
completion, rename, incremental synchronization or cancellation.

## Protocol and limits

Send one JSON-RPC 2.0 object per UTF-8 body. Use a single decimal
`Content-Length` in bytes and end the ASCII headers with CRLF CRLF.
Names are case-insensitive. Other headers such as `Content-Type` are
ignored. The server handles split and pipelined messages synchronously.
An absent ID marks a notification. Unknown notifications are ignored.
Batch requests are unsupported.

| Resource | Limit |
| --- | --- |
| Headers, including terminator | 8,192 bytes |
| Request body | 4 MiB, 32,768 JSON tokens including keys, 128 nested containers |
| Request ID | Signed 32-bit decimal integer or JSON string token up to 65,536 bytes including quotes |
| Open documents | 32, each with a nonempty NUL-free URI up to 4,096 UTF-8 bytes |
| Decoded text | 2 MiB per document, 4 MiB combined |
| Checked snapshot | 65,536 UTF-8 bytes, one diagnostic, up to 64 related locations |
| Private checker reply | 3,072 bytes and 64 JSON tokens, extended to 160 KiB and 2,304 tokens for cycles only. Maximum depth 8 |
| Per-document index | 262,144 tokens plus EOF, 16,384 declarations, 8,192 nested delimiters and the other oindex limits |
| Response body | 2 MiB |

Opening a 33rd URI is ignored until a slot is freed and the URI is opened
again. Text that exceeds the storage budget makes that document unavailable
until a smaller full edit or reopen. A response over budget returns
`-32603` without emitting partial JSON.

Malformed JSON or a JSON parser limit produces `-32700`. Invalid envelopes,
unknown methods, and invalid navigation parameters return `-32600`,
`-32601`, and `-32602`. Requests before initialization return `-32002`,
and requests after shutdown return `-32600`. Bad or ambiguous framing,
oversized frames, truncated messages and detected I/O errors stop the
server with status 2. It never tries to find a new header inside a body.

## Implementation and verification

[build.sh](build.sh) uses Bash and the host Oil seed. It compiles
[prepare.oil](prepare.oil) for the seed CPU, runs it on the trusted oindex
sources, then compiles the server for the requested target. Only the helper
needs filesystem access. It writes temporary copies with the cursor
functions, the output buffer and a recoverable scanner and parser. The
resolver is linked directly. The server collects a bounded response before
emitting its byte length.

The adapter relies on the indexer's statement layout. In fallible unit
functions it checks the error flag after each line ending in a semicolon
and before each `while` iteration. A failed parse returns control to the
server. The build fails on a missing or repeated token limit guard, an
unclosed guarded function or missing cursor and buffer entry points.
[layout.oil](layout.oil) documents the shared workspace. The last requested
index is cached until an edit or a document switch.

[build-checker.sh](build-checker.sh) builds a separate process from the
same compiler, reuse logic, reset primitive and frame checker as ocheck.
The temporary builder emits the real listener executable. The listener
counts instruction template bytes during checks and uses the same
buffered success report as the stdio checker.
[listener.oil](listener.oil) replaces its stdio driver. The private stream
carries the same little-endian request lengths and JSON lines. Detail is
enabled only during dependency ordering. The listener checks the active
parent chain before emitting the compiler's trace. For longer cycles it
sends the closing span with `cycleOmitted` set to `true`.
[cycles.oil](cycles.oil) validates the edge names, byte spans, labels,
kinds, order and closing reference against the current snapshot before
publishing. The server remembers source positions at 256-byte intervals
to handle edges that arrive out of source order. A successful ordinary
check retains ocheck's eligible body cache. The listener captures each
reply outside the compiler workspace. On an error the reset restores the
stack and branches directly to the compiler's existing call to `main`,
preserving both the stream and capture registers. The restarted driver
finishes the capture before clearing the header. A speculative retry
must have an empty capture and rechecks the original frame in full.
The editor's document store stays in the server process.

The private listener accepts `[--stats] '<editor>' SOCKET [--strict-borrows|--checked]`.
The trailing option preserves the label position and the existing frame
format. The listener applies the compiler's option parser on startup and
after each restart. Strict checks use the full reset even on success
because the ordinary cache and selective reset omit loan summaries.
The connection survives and `reused` stays zero even with `--stats`.

Run `bootstrap/tools/olsp/verify.sh` from the repository root. Verification
uses Python 3 as a black-box client. It builds and checks both ELF targets
and runs the host executable. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to a local emulator path to run both, compare reply bytes and
compare both seeds' builds of the server. Tests check the exact generated
source for a small fixture, reject incompatible adapter inputs and exercise
interactive and pipelined traffic, malformed messages, lifecycle errors,
edit recovery, Unicode positions and limits. Symbol ranges are compared
with the oindex CLI on the compiler and example programs, including
[constants](../../tests/const/), [options](../../tests/option/),
[callbacks](../../tests/callbacks/) and [signed ranges](../../tests/signed-native/).
The diagnostic tests compare the listener byte for byte with
`ocheck --stats` for ordinary replies and `oil check --json --detail`
for bounded cycle traces on each target. They check exact reuse counts
and compare signed range errors and published diagnostics with fresh
compiler runs. Two interleaved documents use the same private
callback name with different signatures. The tests distinguish a shadowed
callback from a cycle, repeat unsigned subtraction and argument errors
after body reuse, and check full replacements and recovery. They verify
UTF-16 ranges with both literal emoji and JSON surrogate escapes.
They also exercise the launcher, all three position encodings, client
opt-in, stale updates, size limits, retries, malformed traces and
recovery after losing the checker.

Two documents declare `Slot<T>` with different fields. Both have an
`option<T>` field. In one document a second option supplies the payload
type and in the other a plain `T` can supply it. The replay changes
between `u64`, `bool` and `bytes`, checks how `none` in `if` and `match`
arms gets its type, and rejects conflicting or unsupported substitutions.
It compares each JSON reply with a fresh compiler check and verifies
the first error byte and published UTF-16 range, including a two-unit
emoji. Even repeated generic records require full checks.

Another pair of interleaved documents exercises native array indices,
lengths, literals and calls. This replay uses the launcher's normal mode
without `--stats` and compares each listener reply and published UTF-16
range with a fresh compiler check, independent of body reuse.

The `array_get` replay compares the listener with `ocheck --stats` and
fresh compiler checks. It edits a matched result after body reuse and
switches between the native read and a private function that takes one
argument. Repeated arity errors check the UTF-16 range of a closing
parenthesis and an extra emoji argument, followed by successful repairs.

The `array_set` replay interleaves two documents and compares the listener
with `ocheck --stats` and fresh seed checks. It verifies body reuse when
`result<[u64;N],u64>` appears in a local binding or an unchanged function
signature. A private `array_set` restricts the index in one document.
The tests mark the expected first error byte for each rejection, including
errors in `try`, both match arms and updates to eight-element arrays.
They check each versioned notification in UTF-16, UTF-8 and UTF-32,
including the range of an extra emoji argument sent literally and as
JSON escapes.

The slice loan replay sends the same 34 snapshots across two URIs in
each mode. It starts with ordinary body reuse, swaps generic field types
and order without changing the function bodies, and exercises original,
retained and replaced fields, independent alias groups, nested result
and enum tags, `try` and aliased helper arguments. Each listener reply
matches a fresh seed check with the corresponding flags. The tests
verify the first error byte, versioned UTF-16 ranges and recovery through
the launcher. Three snapshots fail in both modes. Strict checking rejects
eight more, including six overlapping writes.

The [ownership replay](../../tests/ownership-probes/) pairs seven writes
with disjoint repairs. One URI uses the original programs. The other adds
a CRLF and Unicode before the call, then repeats the error with escaped
and literal text. All 42 snapshots pass ordinary checking. Strict checking
rejects 21 at `capture_end`, `run`, `poke` or `edit`. The verifier rebuilds
the compiler from the same [oil.oil](../../oil.oil) as the listener for
each target. It compares replies with fresh checks, verifies the marked
byte and published ranges in all three encodings, and checks that ordinary
body reuse resumes after the replay. Strict sessions keep reuse at zero.

The [optional result replay](result_options.py) checks 41 snapshots in
both ordinary and strict sessions against fresh seed diagnostics. After
each edit it requests symbols, definitions and hovers in every open
buffer, then compares the replies with standalone navigation. Two URIs
share private helper names as their success types change. The tests
distinguish a constant read from a type with the same spelling and check
UTF-16 ranges through malformed annotations and repairs. Both modes
reject 18 snapshots. Strict checking rejects four more when the option
extracted by `try` selects a slice that overlaps a write.
