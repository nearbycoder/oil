# Verified field batches

`obatch` checks a set of [ofield](../ofield/) literal changes as one
patch against an ordered Oil program. It writes one JSON reply to stdout
and leaves the input files untouched. It never runs the program or its tests.

## Try it

From the repository root on Linux x64, Linux ARM64 or Apple silicon, use
the [narrow integer example](../../tests/narrow/widths.oil).

```sh
batch=bootstrap/tools/obatch/obatch
app=bootstrap/tests/narrow/widths.oil
base=$("$batch" snapshot "$app")
"$batch" propose "$base" \
    --set main Packet count 65535 20 \
    --set main Packet length 4294967295 0 \
    -- "$app"
```

The two edits refer to the original `Packet` constructor. Shortening
`length` moves the later `count` literal nine bytes to the left. The
reply gives both the original and resulting spans in source order.

```text
obatch snapshot FILE...
obatch propose SNAPSHOT --set FUNCTION RECORD FIELD OLD NEW [--set ...] -- FILE...
```

Supply **every source in compiler order**. The snapshot is the lowercase
SHA-256 of consecutive `path NUL contents NUL` pairs, including the exact
path spellings. An `ofield snapshot` over those same files also works.
A changed or reordered input invalidates the entire request. Repeating
a file, including through a hard link or another spelling, is an error.
Use regular files and keep the inputs stable throughout verification.

Each `--set` takes the same [function selector](../ofield/#selection-and-checks)
as `ofield`. A bare name must be unique across all inputs. If `left.oil`
and `right.oil` both declare `private fn make`, select them independently
with zero-based indices in the supplied file order, counting empty files.
For example, given matching `Row` constructors in those helpers, use

```sh
base=$("$batch" snapshot types.oil left.oil right.oil)
"$batch" propose "$base" \
    --set 1:make Row step 3 12 \
    --set 2:make Row step 3 4 \
    -- types.oil left.oil right.oil
```

The reply echoes each selector in `function`. Its prefix must agree with
`fileIndex`. A bare `make` rejects the entire batch with
`ambiguous_declaration`, even if only one body contains the requested
label or literal. A bare and qualified selector targeting the same span
give `duplicate_edit`.

## What gets checked

* All selectors resolve in one base index. Each must identify one explicit
  field label in a named function, including labels in immutable updates.
  An inherited field, projection, positional argument, ambiguous label or
  compound expression is ineligible. An earlier edit cannot supply `OLD`
  for a later request. Duplicate and overlapping spans fail the batch.
* `OLD` must be the entire literal. Both spellings must be distinct and
  fit the declared `bool`, `u8`, `u16`, `u32` or `u64` and any inclusive
  range. Use `true`, `false` or canonical unsigned decimal digits.
  Each range endpoint on a selected field must be one decimal literal.
  A named constant, parenthesized value or arithmetic expression rejects
  the entire batch with `unsupported_bound` and no edits.
* The worker copies untouched bytes verbatim, then indexes the complete
  candidate again. Each selector must resolve to the replacement at the
  calculated file and byte offset, with the same type declaration.
* The driver runs `check --json --all` on separate private copies of the
  base and candidate using the local seed. It rejects `use` directives
  and gives the compiler only numbered files in isolated directories.
  No project discovery, implicit imports, application builds or test
  execution occur. A final read checks the original snapshot again.

## Reading the patch

A successful proposal exits 0 with an `oil.batch.v1` object and
`status: "verified"`. The `before` and `after` fields contain the two
successful compiler reports. The `edits` array is sorted by zero-based
`fileIndex` and original `byte`. Each edit includes the selector, the
declared `type` with whitespace and comments removed, and the guards
used by `ofield`.

1. Confirm the requested selectors and literals. Recompute `snapshot`
   on your ordered paths. Check each `file` against `fileIndex` and
   `sha256` against the original file's raw bytes.
2. Verify disjoint half-open spans with
   `0 <= byte < endByte <= file length` and exact `expected` bytes.
   In fresh copies, splice `replacement` from right to left in each file.
3. Check each replacement at `[candidateByte, candidateEndByte)` and
   recompute `candidateSnapshot` with the **original path spellings**
   and new contents. Review and test the complete change before applying.
   There is no filesystem lock or guarantee of behavior.

A refusal exits 2 with `status: "rejected"`, a `reason` and `edits: []`.
Typical reasons include `stale_snapshot`, `imports`, `duplicate_edit`,
`old_mismatch` and `out_of_range`. For `index`, see the nested indexer
error in `detail`. For `base_check` or `candidate_check`, inspect
`detail.diagnostics`. Compiler file names such as `0001` are zero-padded
indices into the supplied list. Candidate diagnostics use candidate offsets.

## Limits and tests

The command accepts 1–128 changes and 1–2,048 files. Both bundles must
fit 2 MiB including one synthetic LF between files and 2,700,000 bytes
with snapshot framing. Synthetic separators are excluded from hashes.
Paths must be valid UTF-8 up to 4,096 bytes. Source NULs are rejected.
System argument and path limits, the [indexer's limits](../oindex/)
including 524,288 tokens, and compiler limits also apply.

The Bash driver builds a private Oil worker on each invocation.
[build.sh](build.sh) compiles the same [snapshot](../ofield/snapshot.oil)
and [field selection](../ofield/select.oil) modules as `ofield`.

Run [verify.sh](verify.sh) with Python 3. It compares the patches with
standalone `ofield`, reconstructs and rechecks candidates independently,
and runs controlled immutable update and private function fixtures. On Linux, set
`QEMU_AARCH64` or `QEMU_X86_64` to verify the other CPU's worker,
private copies, compiler checks and fixture outputs as well.
