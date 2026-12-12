# Plan and check typed renames

[orename](orename) renames several fields, parameters, annotated locals or
guarded enum payloads together in a locked application. Select each symbol
by its owner and spelling. For repeated payload names, also specify the
guarded arm. Save one compact JSON plan for review. Checking the plan can
publish a unified diff of the changed sources and `Oil.lock`. Neither phase
writes to the application.

Use [oagent](../oagent/) for impact queries, single cursor renames,
top-level declarations or adding constructor labels. Both tools use
[oindex](../oindex/). Here each rename must also resolve in reverse, with
the same declared type and exactly the same sites.

## Try a cross-package change

Run in Bash from the repository root on Linux x64 or ARM64. The
[example](example/) uses signed values and a final wildcard. Create its
lock in a disposable copy.

```bash
set -euo pipefail
work=$(mktemp -d)
rename=bootstrap/tools/orename/orename
project=bootstrap/tools/oproject/oproject
cp -R bootstrap/tools/orename/example "$work/app"
"$project" lock "$work/app" > "$work/app/Oil.lock"
"$rename" plan "$work/app" \
    --field Sample value temperature \
    --arm adjust 0 s reading \
    --local main delta offset \
    --local sample value initial \
    --field Sample channel sensor > "$work/plan.json"
cat "$work/plan.json"
"$rename" check "$work/app" "$work/plan.json" -o "$work/change.diff"
cat "$work/change.diff"
cp -R "$work/app" "$work/review"
git -C "$work/review" apply --check "$work/change.diff"
git -C "$work/review" apply "$work/change.diff"
"$project" test "$work/review" --locked --timeout 5
```

The five definitions have 13 references. In `sample`, the label and
parameter in `value: value` become `temperature: initial`. The first arm
of `adjust` reads `reading.temperature` in the predicate and body.
The second arm still uses `s`. The field on `Other`, the comment and
the string literal keep their spellings.

## Selectors and plan

```text
orename plan PROJECT SELECTOR...
orename check PROJECT PLAN -o NEW_PATCH [--timeout SECONDS]
```

| Selector | Definition and references |
| --- | --- |
| `--field RECORD OLD NEW` | One field on that record, its explicit labels including updates, and its projections across all instances and packages. Positional and inherited fields have no spelling to replace. |
| `--local FUNCTION OLD NEW` | A unique parameter or explicitly annotated `let` in that function, plus its in-scope reads. Repeated `let` names are ambiguous even in disjoint blocks. |
| `--arm FUNCTION INDEX OLD NEW` | One guarded enum pattern binding, plus reads in its guard and body. Count only guarded enum arms throughout the function, starting at zero, including nested matches in source order. Check the enum and variant in the plan. |

For `--local` and `--arm`, a bare function name must identify one declaration
across all locked sources. If two files declare `private fn adjust`, use
`--local 0:adjust x input` or `--arm 1:adjust 0 s reading` to choose a file.
The number before `:` is the zero-based source index in `Oil.lock`. Skip the
manifest line and count sources in import order, including transitive
imports. A bare `adjust` fails with `ambiguous_owner` even if only one
function has a binding with that spelling.

Use 1–32 selectors. All address the same original bytes. A duplicate
target, a capture, an unresolved selection, a no-op or a failed inverse
lookup rejects the entire plan. Swapping names already in use requires a
separate intermediate rename. The wildcard spelling `_` is excluded.

Both phases return one `oil.rename.v1` JSON object. Check the exit code
and `ok`. Exit 2 includes a failing `stage`, `reason` and sometimes a
nested tool report in `detail`. Tool errors can also appear on stderr.
Keep the exact bytes of the successful plan, including its final LF.

* `snapshot` binds the host seed, helper images, driver and test inputs,
  manifest digest, ordered project-relative paths and full source bytes.
  A same-length change in another file and a fresh lock invalidate it.
  `lockSha256` and `candidateLockSha256` name the exact lock bytes.
* `plan.files` follows locked import order. `plan.symbols` follows request
  order. Each symbol includes its binding kind, old and new names and
  declared type with trivia removed. Generic fields retain the type
  variable. A private function's `ownerFile` indexes `plan.files` and
  identifies the declaration for replay. The plan reports a borrowed
  parameter with `borrowed: true`.
* `plan.changes` groups sites by enclosing declaration in source order.
  Each site is `[symbolIndex, fileIndex, byte, candidateByte, role]`.
  Indices and file-local UTF-8 byte offsets start at zero. The exclusive
  ends are the offsets plus the corresponding identifier byte lengths.
  Roles are `definition`, `label`, `projection`, `guard` (payload read in a
  guard) and `read`. `plan.references` excludes definitions.
* `plan.tests` lists runnable `[fileIndex, name]` pairs in discovery order.
  Planning checks both programs without running tests. An empty or failing
  suite or an invalid test signature prevents publication in `check`.

## What passes the check

1. [opack](../opack/) verifies the lock. The driver takes private copies
   and checks that the paths and contents reproduce the snapshot. The
   [planner](plan.oil) uses the existing index and scope checks. It
   validates the old spelling at each site and [splices](render.oil)
   only identifier bytes. It indexes the locked candidate afresh, resolves
   every inverse rename and requires equal symbol, site, role, offset and
   test evidence. Undoing all edits must recover every original byte.
2. The host seed checks the original and candidate. On replay the
   [reader](audit.oil) extracts only selectors and a snapshot from the
   saved plan. The driver regenerates the entire plan and requires byte
   equality before running any tests. Reformatting a plan invalidates it.
   A reproducible plan provides no authentication. Review it before use.
3. [oproject](../oproject/) runs both full locked suites, using the
   original report as the baseline for the second run. Both must pass
   with no missing **or added** tests. The reader compares every test
   name, file and location against that tree's independent index. A
   focused report cannot qualify. Each suite gets five seconds by default,
   adjustable from 1 to 86,400 whole seconds. This deadline covers only
   execution of the test binary.
4. Both host application images must be byte-identical. The driver
   regenerates the candidate lock through `oproject lock`, checks both
   private snapshots and rechecks the live input before publishing with
   an exclusive hard link. The receipt identifies the plan, patch, image
   and candidate lock by SHA-256 and reports the number of tests passed
   in each run. No application entry point runs during verification.

Use a trusted, stable project and toolchain. Native tests have no OS
sandbox. Keep `TMPDIR`, redirected reports and the patch outside the
project. The patch needs a fresh name in an existing directory. There is
no checkout lock. Recheck freshness before applying if there are other
writers. Review vendored changes and edits to tests. Passing tests and
identical host images do not establish behavior on other targets.

## Bounds and verification

The driver uses Bash, local file utilities, SHA-256, `diff`, `link` and
the checked-in host seed. The application needs `main`. Compiler, opack
and oindex limits apply, including 1,024 sources, 2 MiB indexed input
including separators and 524,288 tokens. The planner accepts up to 8,192
sites including definitions. Selector words and audited test names have
a 256-byte limit. JSON input is bounded at 8 MiB, 300,000 tokens and 16
levels. The shared declaration reader used by oindex and oproject at
`8d822e80` accepts plain `i64` and bounded signed locals. It rejects
bounded `i64` in record and function signatures, even if the seed accepts
them. The example exercises this distinction with a plain signed field
and a bounded local.

Run [verify.sh](verify.sh) with Python 3 and Git. On Linux set
`QEMU_AARCH64` or `QEMU_X86_64` to run the other architecture and compare
both helpers built by both seeds. The suite compares every selected site
to standalone oindex cursor queries in both directions. It reconstructs
the candidate independently, applies the patch on fresh copies and checks
the lock, both images and the suite. It also injects stale inputs,
changed reference roles, suite drift, timeouts and publication races in
temporary copies.

In the signed example with CRLF in the entry file, the Linux x64 test
measured 1,601 bytes for the complete plan and 6,094 bytes total for five
`oindex --rename-position` replies. These are response bytes on one
fixture. The measurement excludes requests, the diff and verification
costs.
