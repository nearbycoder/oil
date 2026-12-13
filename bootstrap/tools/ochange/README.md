# Change a locked Oil app with ochange

Start with `inspect`. Keep the snapshot and ask for the few declarations,
callers or tests relevant to the change. Review a plan by its SHA-256.
Keep the same private directory until you have verified or reversed it.
Only `apply` and `rollback` write into the project.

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
`tests` for every tested path and name,
`effects` for authorized changes, `impact` for the [invalidation](../oinvalidate/)
causes, or `checks` for the compiler, flags, suites, image and lock hashes.
Forward spans refer to `before`, inverse spans to `after`. The complete inverse
request stays in the private plan under `transaction.inverse`.

`page`, `show` and `diagnostic` return one `oil.change.page.v1` JSON line.
`--budget N` is 256–65,536 UTF-8 bytes including escapes, metadata and LF,
default 1,024. Repeat the same command with `--cursor NEXT` while `next`
is non-null. Only the budget may change. Each continuation binds the
snapshot or report digest, selection, view contents and position. Join
`text` for source and diff. Otherwise append `rows`. For an oversized row,
join decoded `fragment` strings through `more:false`, then parse that JSON
row once. [The verifier](verify.py) includes a complete reader.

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
  Both full nonempty suites must pass with `--must-use --strict-borrows`
  and a five-second execution timeout each. The first suite is the
  baseline for the second. Both host images must build. Test identities,
  declaration order, model identity, API and effects are checked.
  Impact never selects a smaller suite. Keep independent behavior checks.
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
