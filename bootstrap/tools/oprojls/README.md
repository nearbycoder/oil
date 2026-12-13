# Project language server

`oprojls` serves one locked Oil application over stdio. Unsaved changes
in a dependency can produce diagnostics in unopened consumers. Definitions,
references and hover use the same project index as [ocontext03](../ocontext03/).
The server never runs the application, refreshes the user's lock or writes
to project files. The separate [debug adapter](#debug-adapter) launches a
checked build on explicit request. The [VS Code extension](../../../editors/vscode/)
supports both protocols.

## Launch

From a Linux x64 or ARM64 checkout, configure the editor to run the
following command with absolute paths to the launcher and project.

```sh
bootstrap/tools/oprojls/oprojls bootstrap/examples/project --must-use --strict-borrows
```

Use Python 3.8+, Bash, the checkout's native seed and the local utilities
required by [oagent](../oagent/). Keep the checkout stable and use an
executable temporary directory. The launcher builds its helpers there.
Each safety flag is optional and defaults to off. Use
[`--checked`](../../tests/helper-lifetimes/) to enable both rules and
reject tracked writes the compiler cannot prove disjoint from a live loan.
The selected policy applies to each project check, including unsaved drafts.
Configure one server per
project. The command line selects the project even if the editor sends a
different workspace root.

Messages use JSON-RPC 2.0 with a `Content-Length` in UTF-8 bytes and a
blank CRLF line before each JSON body. This complete exchange looks up
`order` in another package from the call on line four of the example.
It reads the initial locked files without opening a draft.

```sh
python3 - <<'PY' | bootstrap/tools/oprojls/oprojls bootstrap/examples/project
import json, pathlib, sys

def send(method, params, **fields):
    msg = dict(jsonrpc="2.0", method=method, params=params, **fields)
    data = json.dumps(msg).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)

uri = pathlib.Path("bootstrap/examples/project/src/main.oil").resolve().as_uri()
send("initialize", dict(capabilities={}), id=1)
send("initialized", {})
send("textDocument/references", dict(textDocument=dict(uri=uri),
     position=dict(line=3, character=23), context=dict(includeDeclaration=True)), id=2)
send("shutdown", None, id=3)
send("exit", None)
PY
```

Expect a declaration in `vendor/stock/order.oil` followed by four references
across three files. The server flushes every response. Send `shutdown` then
`exit` for status 0. Early `exit` returns 1. EOF between messages returns 0.
Invalid framing, headers over 8 KiB, bodies over 16 MiB or a failed initial
lock check exit 2. Malformed JSON within a complete frame gets a parse
error and the next request can proceed.

## Editing and diagnostics

- `initialize` selects the first supported entry in
  `capabilities.general.positionEncodings` (`utf-8` or `utf-16`, default
  UTF-16). Use absolute local file URIs for listed Oil files. Lines and
  characters are zero-based. CRLF, CR and LF each start a new line.
  Offsets count code units and ranges exclude the end.
- `textDocument/didOpen` carries a document URI, version and full text.
  `textDocument/didChange` takes an increasing integer version and a
  nonempty `contentChanges` list. Each entry replaces the entire buffer
  or a `range` in the preceding result. A supplied `rangeLength` must
  match. An invalid range, split scalar, stale version, duplicate open
  or NUL byte produces a `window/logMessage` warning. The complete update
  is rejected. `textDocument/didClose` restores the original locked bytes.
- Each accepted open or change checks the entire current project with
  `check --json --all` plus the selected flags. Identical bytes can reuse
  the previous report. The server sends `textDocument/publishDiagnostics`
  for errors and clears, ending with the changed URI and version even on
  success. Open consumers carry their own current versions. A diagnostic
  highlights one scalar or an empty position at a line ending or EOF.
  Its `data` field contains the unmodified native row, including file,
  code, local and combined bytes and one-based line and byte column.
- The initial [opack](../opack/) `snapshot-locked --manifest-digest`
  stream pins the manifest, ordered paths and original bytes. A private
  copy must replay the exact stream. Drafts replace individual files
  there. A private candidate lock determines the new import order.
  For incomplete imports the seed checks the original list against the
  draft bytes. An absent import can name an unlisted file. The server
  then attaches the error to the edited document and preserves the
  missing path in `data.file`. Unlisted siblings are never copied.
- Each project response and diagnostic batch rechecks the disk snapshot
  and compiler. `textDocument/didSave` and `workspace/didChangeWatchedFiles`
  also trigger this check. A changed or broken lock, manifest, source
  or compiler invalidates cached results, clears prior errors and yields
  `stale_snapshot`. Restore the original bytes or restart with the new
  locked project. The server does not merge external writes into drafts.
  Keep the project stable during capture as required by opack.

## Navigation and headless parity

On the first navigation request after a content change, the server opens
a fresh `Context` on the checked private copy. Requests on a rejected draft
fail with `check_failed` and cannot use the preceding index. Indexing is
synchronous and requires the [context limits](../ocontext03/#full-result-and-source-map),
including a complete application with `main` and at most 2 MiB of
combined input. Diagnostics use the opack limits of 3 MiB per source and
4 MiB combined. There is no background indexing or request cancellation.

- `textDocument/definition` returns the declaration name's location.
  `textDocument/hover` returns the declared signature. For
  `textDocument/references` use `context.includeDeclaration` to optionally
  prepend the definition to the resolved sites in context order. A
  member or type parameter selects its owning declaration. A cursor in
  a comment or on an unresolved name returns null or an empty list.
  Private functions resolve by file and site. The optional request
  `snapshot` or `textDocument.version` guards against a stale position.
- `oil/check` with `{}` returns the complete native `oil.check.v1` result,
  including rejected programs. `oil/state` with `{}` returns the exact
  `Context.before` shared with [otransaction](../otransaction/). Its
  `snapshot` and `sessionSnapshot` identify the agent and session inputs
  respectively. The agent hash binds the native seed, agent helpers,
  manifest and ordered sources. Record safety flags separately.
- `oil/context` and `oil/page` take the [context query](../ocontext03/#selection)
  as params and return the result of `Context.query` or `Context.page`.
  For example, use `{"mode":"refs","name":"tiles::src/left.oil::edge"}`
  with [tiles](../../examples/tiles/). Bare `edge` is ambiguous.
  For numeric `id` or `file` selectors include `snapshot` from `oil/state`.
  These queries always use original UTF-8 bytes regardless of LSP encoding.
  Pagination budgets cover the context page before JSON-RPC framing.
- Errors use JSON-RPC `error.message` for the reason. A stale snapshot
  or version returns `-32801`, a failed check or mismatched build
  `-32803`, and bad selectors or continuations `-32602`.

## Completion and rename

Send `textDocument/completion` with the same `textDocument` and `position`
as a hover. The response is a CompletionList. Request it again when the
prefix changes. Triggers include `.`, `:`, `{` and `,`.

The server combines Linux builtins with visible declarations and the
live prefix. Try the counter's `src/main.oil` at line 4, character 18
(zero-based) for the fields of `bill`. Sibling imports, unused capabilities
in `needs`, parameter types, record labels, qualified variants, simple
bindings and named unit-returning functions after `on_exit` receive
different suggestions. String text and comments suppress suggestions.
An interpolation field re-enters code. This is a best-effort reading of
unfinished code. In particular, complex expressions need a compiler check
to confirm their types.

On an invalid draft only completion can consult the last successful
index, or a separately checked copy of the original locked project.
Supplying a `snapshot` requires the current checked index. Private names
are filtered by path even when imports change order.

For F2 use `textDocument/prepareRename` at an identifier. A hit returns
its `range` and `placeholder`, including a local hit with no global symbol.
Then send `textDocument/rename` with the same coordinates and a `newName`
such as `purchase`. Use `textDocument.version` for an open document and
the `snapshot` from `oil/state` to bind the request to a whole project.
At line 3, character 23 in the same file the rename of `order` returns
five edits. `documentChanges` lists one TextDocumentEdit per affected
file. The version is the current draft version, or null for a closed
file. Each range is relative to the original buffer.

1. The server runs [oindex --rename-position](../oindex/#planning-a-rename)
   on the ordered, checked private files. It validates old bytes,
   disjoint ranges and the exact selected site. The [oagent](../oagent/)
   rewrite helper independently emits the complete candidate sources.
   They must agree byte for byte. This also protects model names, test
   identities and private scope.
2. A separate private lock must preserve import order. The candidate
   must check under the selected policy. Both host builds must produce
   identical executable bytes. A collision, changed image, failed
   check, stale version or stale snapshot returns no edits.
3. The editor applies the complete reviewed WorkspaceEdit. Check for
   other writers before applying, especially to closed files. Save
   each changed file, run the [project baseline](../oproject/#tests),
   review the candidate lock and restart with the new locked inputs.
   The server does not run tests, find downstream users outside the
   application, or include a lock edit. Use [ochange](../ochange/) for
   test evidence and a saved inverse.

## Debug adapter

Use a trusted locked project on Linux x64 or ARM64 with Python 3.8+, Bash,
GDB with MI2 on `PATH` and a local terminal device for the child. Start
the adapter from the checkout root or use [F5 in VS Code](../../../editors/vscode/#debug-a-locked-application).

```sh
bootstrap/tools/oprojls/odebug bootstrap/examples/project
```

The optional `--lock-sha256 HEX` pins the exact lock observed by the
client. The adapter speaks Debug Adapter Protocol over stdio using the
same Content-Length framing as the language server. A request has
`type: "request"`, an integer `seq`, a `command` and `arguments`.

- Send `initialize` with `pathFormat: "path"` and then `launch` with
  `stopOnEntry: true` to pause at the first statement of `main`. The
  launcher checks its compiler against `bootstrap/SHA256SUMS`, verifies
  the locked project, checks with `--json --all --checked` and builds a
  fresh private executable and map with `--checked --map`. It captures
  the [oaddr build snapshot](../oaddr/#exact-build-and-source-context)
  from that pair and every original source in compiler order.
- After `initialized`, use `breakpointLocations` or `setBreakpoints`
  with an absolute `source.path` from the project. A line picks the
  leftmost statement. An optional column must name its exact start.
  A missing or ambiguous start stays unverified. Lines and UTF-16
  columns default to one-based. Both zero-based preferences are honored.
  Each list replaces that file's unconditional breakpoints.
- `configurationDone` runs the fresh image in the project directory.
  The child has the local user's environment and permissions. There is
  no sandbox. Application output and error share a terminal isolated
  from the protocol. There is no interactive input channel. The adapter
  accepts no executable path, attach request, debugger commands, launch
  arguments or replacement environment.
- At `stopped`, use `threads`, `stackTrace`, `scopes` and `variables`.
  On each stop the adapter checks the build and resolves the current
  PC and up to 63 saved callers with `oaddr --neighbors --stack` under
  the saved snapshot. A caller must have a verified call ending at
  its saved address. The display uses the call site. Unmapped runtime
  frames have no source. Integer and boolean arguments are shown only
  for all-scalar signatures available in the checked project index.
  Local-variable slots and expression evaluation are unavailable.
- `next`, `stepIn` and `stepOut` use compiler statement starts and
  verified return PCs. A step can stay on the same source line. There
  is a limit of 4,096 temporary stops per step. Use `continue` to
  resume, `pause` to interrupt a running program and `disconnect` to
  end the adapter after `terminated`. Disconnect or `terminate` while
  running also stops the child. Frame and variable IDs expire on resume.
  A changed lock, source, compiler, map or image invalidates the session.
  Keep open buffers synchronized with disk. A client should stop the
  session on unsaved edits, as the VS Code extension does.

## Resolve a program counter

Supply a trusted executable and map when starting the server. At build
time save both the image SHA-256 and the [oaddr build snapshot](../oaddr/#exact-build-and-source-context).
A source move can leave the image unchanged. The second digest also binds
the exact map and ordered source bytes. This Bash example on Linux x64
uses relative paths in lock order.

```bash
set -eu
work=$(mktemp -d)
root=$PWD
host=linux-x64
bootstrap/tools/oaddr/build.sh "$work/oaddr" "$host"
(
  cd bootstrap/examples/tiles
  files=(src/left.oil src/right.oil src/main.oil)
  seed="$root/bootstrap/seeds/oil-$host"
  "$seed" check --json --all --must-use --strict-borrows "${files[@]}"
  "$seed" build --must-use --strict-borrows --map "$work/map" "${files[@]}" -o "$work/app"
  sha256sum "$work/app"
  "$work/oaddr" --image "$work/app" --snapshot --source src/left.oil \
      --source src/right.oil --source src/main.oil "$work/map"
  "$work/oaddr" --lines "$work/map"
)
bootstrap/tools/oprojls/oprojls bootstrap/examples/tiles --must-use --strict-borrows \
    --image "$work/app" --map "$work/map"
```

After initialization send `oil/address` with the three fields below. Use
an address from the listing and the saved lowercase SHA-256 strings.

```json
{"address":"0x4045e3","imageSha256":"<image digest>","buildSnapshot":"<oaddr digest>"}
```

Each lookup copies the configured artifacts, checks the image digest and
runs `oaddr --image … --expect … --source … --json` against the current
private sources. Neither RPC parameters nor map paths choose input files.
A hit returns `imageSha256`, `buildSnapshot`, `target`, the complete native
`frame` and an LSP `location` with a zero-width range at the statement
or declaration. An unmapped address has `location: null`. A mismatched
image, map or source fails the request without a location.

## Verify

Run `bootstrap/tools/oprojls/verify.sh` from the repository root.
The verifier drives interactive stdio sessions and checks raw compiler
reports, every projected reference and definition in the counter and
tiles examples, full context, paginated results, invalidation and rollback.
It repairs a failed [BUILD-1](../../../bench/agent/edit-oracle/) signature
edit in two open buffers on the large graph. It cross-builds and looks
up mapped Linux x64 and ARM64 programs with both safety flags. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to execute the other
target's application, reader and seed checks as well.

The verifier also replays a three-file rename against the checked project
test baseline in both encodings. With GDB installed it runs the counter,
tests pause and termination, checks changed inputs and steps through a
[generic reading and its cleanup](fixtures/readings.oil). Set
`OIL_REQUIRE_GDB=1` to require the live host checks. QEMU coverage of
the other CPU does not exercise GDB on that CPU.
