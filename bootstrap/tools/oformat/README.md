# oformat

Get guarded, versioned LSP text edits for one freestanding Oil document.
The standalone executable reads a single UTF-8 JSON request on stdin through
EOF and writes a single JSON reply. It has no filesystem or network effects
and never executes the source. It does not register an editor capability,
run a language server or use JSON-RPC framing.

## Try it

From the repository root on Linux x64 or ARM64, use Bash, awk and the host
seed to build to a fresh path. The script enables `--must-use` and
`--strict-borrows` for the entire adapter. An optional second build
argument selects `linux-x64` or `linux-arm64`.

```sh
work=$(mktemp -d)
bootstrap/tools/oformat/build.sh "$work/oformat"
"$work/oformat" <<'JSON'
{
  "textDocument": {"uri":"untitled:a","version":7,"text":"a+b"},
  "snapshot": {
    "uri":"untitled:a","version":7,
    "sha256":"300273daf0bb57c239f83585d71ced54ce6b3b5fb81615abbeeb3f9cf5fae92f"
  }
}
JSON
```

This inserts spaces at characters 1 and 2 and a final LF at character 3.
Use `--crlf` for CRLF output, including the final newline. The default is LF
even for CRLF input. As in [ofmt](../ofmt/), `--width N` sets a soft width
in bytes from 40 to 240, default 96. Each flag may occur once.

## Snapshot and reply

Capture `snapshot` when requesting a format. Populate `textDocument` from
the current editor buffer when dispatching the work. All six fields are
required. Unknown fields and duplicate keys, including escaped duplicates,
are rejected. Both URIs must be the same nonempty NUL-free string, compared
as decoded UTF-8 without URI normalization. Both versions must be equal
signed 32-bit decimal JSON integers. The hash is lowercase SHA-256 over
the decoded text encoded as UTF-8, including every original line ending.
In Python use `hashlib.sha256(text.encode("utf-8")).hexdigest()`.

Success exits 0, including when formatting would change the document.
The example's reply contains the following fields.

```json
{
  "schema":"oil.format.v1",
  "ok":true,
  "sha256":"300273daf0bb57c239f83585d71ced54ce6b3b5fb81615abbeeb3f9cf5fae92f",
  "inputBytes":3,
  "outputBytes":6,
  "changed":true,
  "positionEncoding":"utf-16",
  "edit":{
    "textDocument":{"uri":"untitled:a","version":7},
    "edits":[
      {"range":{"start":{"line":0,"character":1},"end":{"line":0,"character":1}},"newText":" "},
      {"range":{"start":{"line":0,"character":2},"end":{"line":0,"character":2}},"newText":" "},
      {"range":{"start":{"line":0,"character":3},"end":{"line":0,"character":3}},"newText":"\n"}
    ]
  }
}
```

**Recheck the URI, version and input hash against the live buffer before
applying.** The process can only check the supplied snapshot. Discard the
reply if the document changed while formatting. The `edit` field is an LSP
`TextDocumentEdit` suitable for `WorkspaceEdit.documentChanges`. All ranges
are half-open in the original document. Apply together or in reverse order.
Canonical input gives `changed: false` and an empty `edits` array.

Positions start at zero. CRLF counts as one break, lone CR and LF also
start lines, and a tab counts as one UTF-16 unit. Supplementary scalars
take two units. The adapter uses ofmt's lexer, grouping and layout directly.
It trims each changed gap from `ofmt --edits` by its common prefix and then
suffix, treating CRLF as indivisible on both sides. This gives at most one
edit per gap, in order, without crossing a token or splitting a scalar.
Comment text, including trailing spaces, and literal spelling survive.
In `print(f"  🧭 {n+1}  ")`, the adapter inserts spaces around `+` and
keeps both pairs of literal spaces. It uses UTF-16 positions for the edits,
counting the compass as two units. Expressions can contain quoted strings,
comments and nested [interpolations](../../tests/native-interpolation/).
Before emitting edits it checks the stored ranges, whitespace and unchanged
bytes against the complete formatted output.

For example, `let r:result<option<bytes>,u64>=ok(some("sample"));`
keeps the joined `>=` token. At width 40 the initializer starts on a
new line. If a space or comment separates `>` from `=`, the edits keep
them as two tokens. A balanced but incomplete assignment can still
produce edits. Check the rewritten buffer for compiler diagnostics.

## Failures and limits

A rejected request exits 2 with `schema`, `ok: false` and `code`, without an
edit. Invalid CLI flags print usage to stderr, leave stdout empty and
exit 2 even if the write returns an error. A broken pipe can still
terminate the process via `SIGPIPE`. Discard partial output on an I/O failure.

| Code | Meaning |
| --- | --- |
| `stale_snapshot` | URI, version or source digest differs |
| `invalid_request`, `invalid_uri`, `invalid_version`, `invalid_snapshot`, `invalid_text` | Wrong fields, types, bounds or hash spelling |
| `invalid_json`, `request_limit` | Malformed UTF-8, escapes or JSON, more than 32 tokens or 3 container levels, or more than 4 MiB on stdin |
| `source_limit`, `output` | Decoded text or formatted output exceeds 2 MiB |
| `lex`, `groups` | Formatter error with original zero-based byte offset in `byte` |
| `layout_mismatch`, `io` | Internal edit validation or input read failed |

URIs are limited to 4,096 decoded bytes each. Source must be NUL-free.
The formatter accepts fragments and checks lexical boundaries and delimiter
pairs, up to 1,048,576 tokens and 2,048 nested pairs. Use `oil check` for
full grammar, types and effects. The reply streams in chunks and can be
much larger than the source. There is no range formatting or persistent
document state.

## Verify

Run `bootstrap/tools/oformat/verify.sh` with Python 3. It builds both Linux
targets, checks their ELF layouts and compares each bootstrap source against
both plain `ofmt` and `ofmt --edits`. Tests apply edits in an independent
UTF-16 buffer, check token identity and exercise mixed line endings, Unicode,
stale guards, malformed requests and limits. They reconstruct the
[native array](../ofmt/tests/arrays.oil), [checked update](../ofmt/tests/array-set.oil)
and [enum, cleanup and interpolation](../ofmt/tests/native.oil)
examples from compact input. The tests cover UTF-16 positions after a
supplementary character, comments inside array result types, joined `>=`
tokens, separated variant qualifiers and nested calls with CRLF output.

The verifier rebuilds the native compiler and checks the
[optional success examples](../../tests/result-options/) after applying
edits to compact input. For invalid annotations and calls, it translates
UTF-16 positions through the edits and compares fresh diagnostics with
[ounmap](../ounmap/) on both snapshots. It checks the first and last
included bytes of the bad argument and its parameter. Lexical and
delimiter errors must instead report the original byte with no edits.

Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to run both targets and compare binaries from both
seeds as well as response bytes.
