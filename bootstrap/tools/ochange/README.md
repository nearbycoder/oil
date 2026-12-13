# Change a locked Oil app with ochange

Start with `inspect`. Keep the snapshot and ask for the few declarations,
callers or tests relevant to the change. Review a plan by its SHA-256.
Keep the same private directory until you have verified or reversed it.
Only `apply` and `rollback` write into the project.
For a function or type change, start with [the three-package example](#refactor-across-packages).

## Try one change

From the checkout root, use Bash, Python 3.8+ and the matching native seed
on Linux x64, Linux ARM64 or Apple silicon. Use trusted policies and projects.
**Planning runs project tests on the host without a sandbox.** This walkthrough
uses a disposable copy of [route](../omigrate/route/).

```sh
set -eu
c=bootstrap/tools/ochange/ochange
work=$(mktemp -d)
export OCHANGE_DIR="$work/reports"
app="$work/app"
cp -R bootstrap/tools/omigrate/route "$app"
read_key() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }

"$c" inspect "$app" > "$work/start"
before=$(read_key snapshot < "$work/start")
"$c" page "$app" "$before" impact routes::Route
"$c" page "$app" "$before" source routes::velocity

"$c" plan "$app" "$before" < bootstrap/tools/omigrate/speed-limit.json > "$work/proposal"
cat "$work/proposal"
plan=$(read_key planSha256 < "$work/proposal")
after=$(read_key after < "$work/proposal")
"$c" show "$plan" diff --budget 4096 |
    python3 -c 'import json,sys; p=json.load(sys.stdin); assert p["next"] is None; print(p["text"],end="")'
"$c" show "$plan" tests
"$c" show "$plan" effects
```

Review the diff, including `Oil.lock`. Existing constructors should acquire
`none`. A route update should keep the current cap unless the editor supplies
one. Continue in the same shell with the two original digests.

```sh
"$c" validate "$app" "$before" "$plan"
"$c" apply "$app" "$before" "$plan"
bootstrap/tools/oproject/oproject build "$app" --must-use --strict-borrows -o "$work/run"
"$work/run"
"$c" rollback "$app" "$after" "$plan"
diff -ru bootstrap/tools/omigrate/route "$app"
```

The command originally printed 12 and 16. It should now print 12 twice
because a cap of 16 cannot accelerate a route scheduled for 12. The final
diff should be empty. Keep the project path, reviewed plan digest and both
snapshots together. A snapshot identifies identical locked inputs across
copies, so always check the destination path too.

## Refactor across packages

The [billing app](billing/) has consumers in the rates, invoices and
billing packages. [change-signature.json](change-signature.json) turns
the hard-coded price in `charge` into a parameter. All eight calls keep the
old price, including the nested calls in `main`. Planning runs the full
project tests on the host. Use a trusted project and a fresh working copy.

```sh
set -eu
tool=bootstrap/tools/ochange
c="$tool/ochange"
work=$(mktemp -d)
export OCHANGE_DIR="$work/store"
app="$work/app"
cp -R "$tool/billing" "$app"
read_key() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
before=$("$c" inspect "$app" | read_key snapshot)
"$c" page "$app" "$before" refs rates::charge --budget 4096
"$c" plan "$app" "$before" --checked < "$tool/change-signature.json" > "$work/plan"
plan=$(read_key planSha256 < "$work/plan")
after=$(read_key after < "$work/plan")
"$c" show "$plan" diff --budget 8192
"$c" show "$plan" repairs
"$c" show "$plan" affected
"$c" show "$plan" tests
"$c" show "$plan" checks
"$c" show "$plan" inverse --budget 4096
"$c" validate "$app" "$before" "$plan" --checked
```

Review the source and lock diff, test identities and inverse before
publishing. Three tests are affected. All four must pass. In the same
shell, apply the plan and try a client that varies the price.

```sh
"$c" apply "$app" "$before" "$plan"
case "$(uname -sm)" in
  'Linux x86_64') seed=bootstrap/seeds/oil-linux-x64 ;;
  'Linux aarch64') seed=bootstrap/seeds/oil-linux-arm64 ;;
  'Darwin arm64') seed=bootstrap/seeds/oil-macos-arm64 ;;
  *) exit 1 ;;
esac
"$seed" check --json --all --checked "$app/vendor/rates.oil" "$tool/observe-rate.oil"
"$seed" build --checked "$app/vendor/rates.oil" "$tool/observe-rate.oil" -o "$work/observer"
"$work/observer" > "$work/prices"
python3 -c 'import sys; assert list(map(int,sys.stdin)) == [n*p for n in range(17) for p in range(9)]' < "$work/prices"
"$c" rollback "$app" "$after" "$plan"
diff -ru "$tool/billing" "$app"
```

The observer checks 153 totals. The final diff should be empty.
[verify_refactor.py](verify_refactor.py) checks the same workflow for a
rename and for a parameter permutation with removal. It also verifies
that a discarded argument cannot silently remove a print.

### Refactoring policies

Each `oil.change.refactor.v1` request specifies exactly one operation.
The shared keys are `schema`, `operation`, `target`, `reason` (nonblank)
and `allowApiChange` (boolean, true for a shared declaration).
Use a qualified target from `page ... symbols`, including the path for a
private function. A bare name must resolve uniquely. Additional required
keys depend on the operation.

| Operation | Additional keys | Effect |
| --- | --- | --- |
| [renameSymbol](rename-symbol.json) | `new` | Rename a function, constant, record or enum and all resolved references, including callbacks. Transfer the exact ordered effects to the new name. |
| [changeSignature](change-signature.json) | `parameter`, `replaceLiteral` | Append a scalar parameter and supply one default value at every direct call. Optionally replace a unique literal in the function body with the new parameter. |
| [changeSignature](reorder.json) | `order`, `remove` | Reorder existing scalar parameters, drop unused ones or do both. Update all direct calls. |
| [renameField](../ovariant/rename-field.json), [renameVariant](../ovariant/rename-variant.json) | `old`, `new` | Rename a member and its resolved labels, projections, constructors or patterns. |
| [addVariant](../ovariant/add-variant.json) | `like`, `new`, `wildcards` | Copy a variant's payload and explicit match arms, preserving existing wildcards. See [ovariant](../ovariant/). |

For an addition, give `parameter` exactly `name`, `type` and `default`.
The default is a JSON unsigned integer for `u64`, a boolean for `bool`
or a string for `bytes`. The encoded literal fits 256 bytes.
`replaceLiteral: true` requires one body token with that exact spelling.
A fresh parameter name must be absent from the function's tokens. With
`replaceLiteral: false` the body stays unchanged.

For a permutation, list every current parameter name once across `order`
(the desired order) and `remove` (explicit removals). Both arrays are
required. All parameters must be `u64`, `bool` or `bytes`. Every argument
must be one literal or identifier token. A call or other expression
anywhere in the list fails with `argument_order`, even for a pure helper.
A removal fails if the body contains the parameter's spelling, including
as a field name. Comments that would be lost in the list edit are refused.

Both signature forms refuse indirect uses such as callbacks and deferred
handlers. Use `page ... refs TARGET` to inspect those sites. The planner
checks the [Oil index](../oindex/) against the locked context and resolves
the candidate again to verify the proposed changes. Only files in this
locked project participate. Check any external consumers independently.
Refactoring policies are limited to 16 KiB of compact JSON and 16,384
edits. They cannot rename models, change `main` or alter test identities.
Only generated edits may update calls inside tests.

## Ask for one view

Use `ochange page PROJECT SNAPSHOT VIEW [SELECTOR]` for a live project.
Every call opens a fresh [ocontext03](../ocontext03/) session and checks
the supplied snapshot. A selector is a name, qualified name or decimal
declaration ID. For the two private `selected` functions, use
`transit::src/editor.oil::selected` or `transit::src/main.oil::selected`.

| Live view | Result |
| --- | --- |
| `files` | File index, package, relative path and SHA-256 in compiler order |
| `symbols [NAME]` | Qualified names, IDs, signatures, file indices and declaration spans |
| `source NAME` | Exact declaration text |
| `refs NAME` | Resolved sites in [context order](../ocontext03/#pagination), each `[owner,target,file,start,end,line,column,kind,name]` with `callEnd,arguments` appended for calls |
| `impact NAME`, `deps NAME` | Transitive users or dependencies, shortest distance, ID, qualified name and declared effects |
| `tests [NAME]` | Full discovered suite or the tests in that symbol's impact set |
| `effects [CAPABILITY]` | Effectful functions, optionally filtered by a capability such as `stdout` |

IDs and file indices start at zero. Spans are half-open file-local UTF-8
byte ranges. Lines and byte columns start at one. Reacquire IDs after edits.

Use `ochange show PLAN_SHA256 VIEW` for saved evidence, even after rollback.
Choose `files` for paths in publication order, `diff` for source and lock
changes, `edits` or `inverse` for exact spans, `policy` for the request,
`tests` for every tested path and name, `affected` for stable test IDs
reached from changes in either dependency graph,
`effects` for authorized changes, `impact` for the [invalidation](../oinvalidate/)
causes, or `checks` for the compiler, flags, suites, image and lock hashes.
Forward spans refer to `before`, inverse spans to `after`. The complete inverse
request stays in the private plan under `transaction.inverse`.

For a compact list of machine-readable replacements, use
`ochange show PLAN_SHA256 repairs`. Its rows are
`[relativePath,startByte,endByte,oldText,newText]` in source order.
All spans address the original snapshot. An empty old string means insert.
To reconstruct the proposed source in memory, verify each old span and
splice in reverse order. Review the lock in `diff` and publish via `apply`.
On a rejected refactoring, `error.repair` when present gives the policy
`field` to review and a live `view`. Use `symbols` without a selector and
`refs` or `source` with the requested target.

`page`, `show` and `diagnostic` return one `oil.change.page.v1` JSON line.
`--budget N` is 256–65,536 UTF-8 bytes including escapes, metadata and LF,
default 1,024. Repeat the same command with `--cursor NEXT` while `next`
is non-null. Only the budget may change. Each continuation binds the
snapshot or report digest, selection, view contents and position. Join
`text` for source and diff. Otherwise append `rows`. For an oversized row,
join decoded `fragment` strings through `more:false`, then parse that JSON
row once. [The verifier client](client.py) includes a complete reader.

## Plan your own edit

`ochange plan PROJECT SNAPSHOT` reads one UTF-8 JSON policy from stdin.
Use the [field policy](../omigrate/speed-limit.json) for an optional record
field. [omigrate](../omigrate/) checks constructor coverage, explicit API
authorization, missing values, update semantics and manual choices.

For an independent example, [reset.json](reset.json) works on a copy of
[events](../../examples/events/). Inspect `events::adjust` and `events::main`.
Button 4 used to be missing. The new handler resets an unmuted mixer to
level 2 and reports disabled when muted. The default replay now includes 4.
This uses `oil.change.replace.v1`, with exactly `schema`, a nonblank `reason`,
`effectChanges` and 1–16,384 `changes`. Each `{file,name,old,new}` replaces
one nonempty, unique literal in an original function. Use a relative path
and enough original text to disambiguate. Shared signatures stay fixed.
Both policies refuse manual edits to discovered tests. Declare every
ordered [effect change](../otransaction/#edits-and-intent), including
private functions. Use `[]` when unchanged.

## Guards and recovery

- A proposal runs [otransaction](../otransaction/) on private copies.
  Both full nonempty suites must pass with `--must-use --strict-borrows` by default
  and a five-second execution timeout each. The first suite is the
  baseline for the second. Both host images must build. Test identities,
  declaration order, model identity, API and effects are checked.
  Impact never selects a smaller suite. Keep independent behavior checks.
- Add `--checked` to `plan` to use the stronger compiler checks for both
  projects, test suites and builds. Validation, apply and rollback retain
  that choice. Passing `--checked` on replay refuses a weaker plan. The
  auxiliary context and invalidation tools keep their own check flags.
- `validate` and `apply` require the **before** snapshot and recompute the
  entire plan. `rollback` requires **after**, validates the inverse, restores
  a private copy and regenerates the original plan. It checks both images
  and both trees before publication. Keep the host, seed and tools stable.
  The journal and advisory lock are shared with [omigrate](../omigrate/#locking-and-recovery).
  Keep other writers away. After interruption use
  `bootstrap/tools/omigrate/omigrate recover PROJECT` before retrying.
  Uncoordinated readers can see individual renames.
- Summaries and refusals use `oil.change.v1`. Exit 0 means success. Exit 2
  carries `error.code`. When present, pass `error.diagnosticSha256` to
  `ochange diagnostic DIGEST` for failing sites or tests. Candidate locations
  refer to the rejected version. The underlying driver may truncate its
  message at 1,024 characters. Reinspect on `stale_snapshot`, review the lock
  on `lock`, and replan on `report_changed` or `plan_changed`.
- Use a trusted, owner-only `OCHANGE_DIR` outside the project on an
  executable filesystem. It defaults to `~/.local/state/ochange`.
  Plans and diagnostics can contain source text. Each `DIGEST.json` is
  mode 0600, sorted compact UTF-8 JSON without final LF. Its name is the
  SHA-256 of those exact bytes. Reads recheck the digest. Field plans
  retain the original `omigrate` wire format. Remove the private directory
  when you no longer need rollback or evidence.
- The locked application needs `main` and at most 2 MiB combined source.
  Policy input is limited to 64 MiB. Reports must be smaller than 64 MiB.
  Transaction requests and inverses retain their 16 MiB limit. Page
  budgets bound replies only. The tools still inspect the whole project.

## Reproduce the reply sizes

Run `bootstrap/tools/ochange/verify.sh`. The [recorded run](report-linux-x64.json)
used checkout `a1c6d38f` plus this directory, native Linux x64 seed
`7356f82917f80e5399250485f92b321b6a1e03b596ce63f385518925736c635d`,
the compiler's `check --json` via oagent, and the strict suite and build
flags above. Each measured reply was identical on two fresh copies.
The report contains the byte count of each exact stdout line and SHA-256
of the concatenated lines per command. The counts below include LF and
all continuations at 1,024 bytes per page.

| Bytes | Route · `routes::Route` | Events · `events::adjust` |
| --- | ---: | ---: |
| Original Oil sources | 1,835 | 4,670 |
| Saved plan | 49,418 | 49,889 |
| Inspect / plan | 226 / 374 | 226 / 374 |
| Source / references / impact | 192 / 1,318 / 956 | 564 / 219 / 841 |
| Whole diff / inverse edits | 2,576 / 733 | 1,431 / 451 |
| Validate / apply / rollback | 494 / 491 / 494 | 494 / 491 / 494 |
| Rejected plan / diagnostic / stale apply | 149 / 306 / 158 | 149 / 302 / 158 |

The verifier checks all four tests per project, independently validates
the inverse, runs both programs before and after and runs the restored
programs again. It checks a separate route observer and 125 mixer traces
per version, including all ten digits at every level and mute state.
Some complete views exceed the original source size. These measurements
exclude requests and describe only these public examples. They do not
measure agent task completion, time or token usage.
