# Checked project transactions

`otransaction` checks a proposed set of source edits on private copies of a
locked application. It returns reviewable byte replacements, both locks,
host image hashes and a request that reverses the proposal. It never applies
edits to the caller's project. Existing Oil 0.2 tools and locks work unchanged.

Run from the repository root on Linux x64, Linux ARM64 or Apple silicon.
The Python 3.8+ driver uses only the standard library, the checkout's seed,
Bash and the local utilities required by [oagent](../oagent/) and
[oproject](../oproject/). The [Oil collector](facts.oil) uses the same parser,
rows, test predicate and digest as [osession](../osession/). No download,
installed compiler or registry is needed. Use trusted inputs and a stable
checkout. Validation executes compiled project tests without an OS sandbox.

## Try a request

This example changes a printed message in the [counter](../../examples/project/).
The project remains available for a second validation of the same request.

```sh
set -eu
tx=bootstrap/tools/otransaction/otransaction
project=bootstrap/examples/project
work=$(mktemp -d)
"$tx" describe "$project" > "$work/context.json"
python3 - "$work/context.json" "$project" > "$work/request.json" <<'PY'
import json, pathlib, sys
before = json.loads(pathlib.Path(sys.argv[1]).read_bytes())["before"]
main, = [d for d in before["declarations"] if d["name"] == "main"]
path = pathlib.Path(sys.argv[2]) / before["files"][main["file"]]["path"]
old = b"Remaining stock"
start = path.read_bytes().index(old, main["start"], main["end"])
edit = dict(id=main["id"], file=main["file"], start=start, end=start+len(old),
            old=old.decode(), new="Available stock")
intent = dict(kind="replace", reason="Clarify the stock message",
              allowApiChange=False, effectChanges=[])
print(json.dumps(dict(schema="oil.transaction.request.v1", before=before,
                      intent=intent, edits=[edit])))
PY
"$tx" validate "$project" < "$work/request.json" > "$work/reply.json"
python3 -m json.tool "$work/reply.json"
```

## Version 1 contract

[contract.schema.json](contract.schema.json) defines the closed JSON shapes.
Use `#/$defs/request` for input and `#/$defs/reply` or `#/$defs/refusal` for
validation output. The following semantic rules also apply.

- `describe PROJECT` returns `{"schema":"oil.transaction.context.v1","ok":true,"before":State}`.
  It runs `oagent context PROJECT main` on a private locked copy and indexes
  the full project. It does not execute tests.
- `validate PROJECT` reads one UTF-8 JSON object through EOF, at most
  16 MiB including whitespace. Duplicate keys, unpaired surrogates, floats,
  exponents, unknown keys and unsupported versions are refused. Use
  nonnegative integers for IDs and coordinates. Object order is immaterial.
  Array order matters. Every command writes one JSON line except `--help`.
- Send `{"schema":"oil.transaction.request.v1","before":State,"intent":Intent,"edits":[Edit,...]}`.
  Copy `before` unchanged. All fields are required. The validator compares
  each against a fresh inventory before editing. Only locked paths from
  [opack](../opack/) are opened as project sources.

Append [`--checked`](../../tests/helper-lifetimes/) to either command to
require both safety checks and reject tracked writes whose destination
cannot be proven disjoint from a live loan. `describe PROJECT --checked`
checks the locked copy without running tests. `validate PROJECT --checked`
enforces the policy on both full test suites and both builds. Successful
checked replies include `"flags":["--checked"]`. A request can also
select this policy with the same optional field. The inverse request
retains it so a plain `validate PROJECT` replays the checked policy.

### State and conflict preconditions

| Field | Meaning |
| --- | --- |
| `target` | Native host from `oagent`, one of `linux-x64`, `linux-arm64`, `macos-arm64`. A transaction is local to that host target. |
| `snapshot` | Checked `oil.agent.v1` snapshot, binding seed, packager, agent helpers, manifest and ordered source paths and bytes. |
| `sessionSnapshot` | `oil.session.v1` SHA-256 over concatenated `path NUL contents NUL` pairs using the exact relative paths in `files`. Use this digest for session queries. |
| `manifestSha256`, `lockSha256` | Digests of the complete `Oil.pack` and `Oil.lock` bytes, including line endings. All SHA-256 strings use 64 lowercase hexadecimal characters. |
| `files` | Ordered `{path,package,sha256}` rows from `opack graph-locked` in compiler order. `package` is the owning manifest package. |
| `declarations` | All `{id,name,kind,file,start,end,signature,effects}` rows in source order. The pair `(snapshot,id)` identifies a declaration, including either of two private functions with the same spelling. Use the indexed signature and ordered declared capabilities. |
| `tests` | All runnable shared `test_*() -> bool` functions without effects in source order. Each row is `{file,name}` with a project-relative path string for `file`, as in `oproject`. Private helpers are excluded. |

### Edits and intent

Each edit has `{id,file,start,end,old,new}`. Declaration IDs and file
indices start at zero. Both declarations and edits use half-open,
file-local UTF-8 byte offsets. Preserve CRLF and tabs. Both endpoints must
lie on character boundaries within the specified declaration. Supply the
exact original text in `old` and replacement text in `new` without NULs.
An empty `old` inserts and an empty `new` deletes. Supply 1–16,384 changes
in strictly increasing `(file,start)` order, all relative to `before`.
Overlaps, duplicate starts, no-ops and an empty net change fail. The inverse
must also meet these rules in `after`. Merge adjacent edits if deleting
text would give two inverse edits the same start.

`intent` requires `kind` (`replace` or `migration`), a nonblank `reason`,
boolean `allowApiChange` and an `effectChanges` array. A change to the
set of shared signatures by file requires both `migration` and
`allowApiChange: true`. This covers names, types, fields, variants and
constant initializers. Private functions are excluded. Model declarations
must keep their normalized signatures, including name and revision.

Declare every change to a function's ordered `needs` list separately, even
on a private function. List exact `{file,name,before,after}` rows sorted by
file index and then ASCII name. Use `[]` for missing or pure functions.
Renaming an effectful function removes its old entry and adds a new one.
Use `"effectChanges":[]` when nothing changes. For example, adding a
capability to the example's `main` needs this row.

```json
{"file":2,"name":"main","before":["stdout"],"after":["stdout","stderr"]}
```

### Validation, replay and failures

The validator regenerates the candidate lock and checks the whole
application. Both versions must have the same nonempty set of test paths
and names. By default it runs full locked `oproject test --must-use --strict-borrows`
suites with a five-second execution timeout each, using the original
report as the candidate baseline. It builds both host images with the same
flags, verifies inverse byte replay and rechecks the original locked input
before replying. File order and manifest stay fixed.

Exit 0 with `oil.transaction.reply.v1` and `ok: true` returns `before`,
`intent`, `edits`, the new `after` state, exact `lock.before` and
`lock.after` text, and `images.before` and `images.after` executable
SHA-256 values. `inverse` is another v1 request, with recomputed offsets,
IDs, state and reversed effect permissions. It preserves the original
reason. To replay on a fresh copy, verify `before`, apply the edits in
descending order per file and write `lock.after`. Check that `describe`
now matches `after` before passing `inverse` to `validate` on that copy.
Applying the returned reverse edits and lock restores the original bytes.

Exit 2 returns the command's response schema, `ok: false` and
`error: {code,message}`. Branch on `code`. The schema lists every code.
For `lock`, recheck the committed lock and manifest. For `stale_*`,
`target` or `conflict`, reacquire the snapshot and replan. For `symbol`,
`span`, `overlap`, `old_text` or `inverse`, recheck the edit coordinates
and original bytes. No partial transaction is returned.

Version 1 covers existing files and declaration-local ranges in UTF-8
applications with `main`. The [index limits](../osession/#context-and-limits)
include 2 MiB of combined source. The tool holds no writer lock and provides
no atomic apply. A writer must guard against races after validation.
Matching test membership cannot detect a weakened assertion. Keep separate
behavioral checks for any intended migration.

## Verification

Run `bootstrap/tools/otransaction/verify.sh`. It checks wire shapes and
session parity, exercises an optional-field migration, same-named private
helpers, multibyte edits and effect permissions, then independently applies
and reverses the proposals and runs the built programs. It also rejects
stale and conflicting edits, lost or moved tests and incomplete migrations.
The weakened-assertion example passes the project suite while changing
the answer from 12 to 0. The independent output oracle catches it.
On Linux, `QEMU_AARCH64` or `QEMU_X86_64` enables execution of the other
Linux target's Oil fact collector. Project tests and images run on the host.
