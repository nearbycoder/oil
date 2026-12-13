# Reversible field migrations

`omigrate` adds one optional field to an existing record in a locked Oil
application. The [route example](route/) changes a shared model, an editor
and a command in one transaction. The tool plans the mechanical changes.
The [policy](speed-limit.json) also supplies the application decisions that
a type alone cannot express.

Use Python 3.8+, Bash and a native checkout seed on Linux x64, Linux ARM64
or Apple silicon. The driver uses the Python standard library and the local
[project tools](../oproject/). Run it on trusted projects and requests.
Validation executes project tests on the host without a sandbox. Keep the
checkout stable and `TMPDIR` outside the project.

## Try the route change

Run from the repository root. Use a disposable copy and keep the plan
outside the project. The same plan drives validation, apply and rollback.

```sh
set -eu
tool=bootstrap/tools/omigrate
migrate=$tool/omigrate
work=$(mktemp -d)
cp -R "$tool/route" "$work/app"
"$migrate" plan "$work/app" < "$tool/speed-limit.json" > "$work/plan.json"
python3 -c 'import json,sys; print(json.load(sys.stdin)["diff"])' < "$work/plan.json"
"$migrate" validate "$work/app" < "$work/plan.json"
"$migrate" apply "$work/app" < "$work/plan.json" > "$work/apply.json"
bootstrap/tools/oproject/oproject build "$work/app" --must-use --strict-borrows -o "$work/run"
"$work/run"
"$migrate" rollback "$work/app" < "$work/plan.json" > "$work/rollback.json"
diff -ru "$tool/route" "$work/app"
```

Originally an edit set the scheduled speed directly. The command printed
`12` then `16`. The migrated editor sets a cap. The command now prints
`12` twice. `Route.speed` keeps the schedule and `Route.speed_limit` records
an independent `option<u64>`.

| Input | Result |
| --- | --- |
| Legacy construction | Initialize the cap to `none`. Use the original schedule. |
| Missing edit | Keep the complete current route, including an existing closure. |
| `some(0)` | Store zero and close the route. Renumbering retains the closure. |
| `some(1)` through `some(16)` | Store the requested cap. Travel at the lower of the schedule and cap. |
| Larger input | Return `err(RouteError.InvalidSpeed(value))` with the full input. Keep the previous state. |

## Version 1 policy

`plan PROJECT` reads a single UTF-8 JSON object. Start from
[speed-limit.json](speed-limit.json). All keys are required. Unknown and
duplicate keys fail. Decimal coordinates must be integers. The driver
limits JSON input to 64 MiB. The underlying transaction request and its
inverse each have the [transaction limits](../otransaction/README.md).

| Property | Required meaning |
| --- | --- |
| `schema` | `oil.migrate.field.v1` |
| `record` | Exact `package::Record` in the locked project. The context resolves the declaration ID within its snapshot. |
| `field`, `type` | Fresh field identifier and one of `option<u64>`, `option<bool>`, `option<bytes>`. The compiler enforces layout and argument limits. |
| `missing` | `"none"` authorizes initializing every complete legacy constructor with an absent value. |
| `updates` | `"preserve"` makes the automatic pass inherit the field from every `..base`. |
| `reason`, `allowApiChange` | A nonblank explanation and JSON `true` authorize the API change. |
| `effectChanges` | Exact ordered [transaction effect rows](../otransaction/README.md), including private changes. Use `[]` for no changes. |
| `changes` | Explicit function edits, or `[]` for the automatic pass alone. |

Each manual edit has `file` (project-relative path), `name` (function),
`old` (nonempty original text) and `new` (replacement text). The old text
must occur exactly once in that declaration. This is a literal byte match
and can include comments or whitespace. Use enough surrounding text to
select the intended site. Every edit refers to the original source.
Conflicting edits or inserts at the same byte fail. For an intended new
override, the policy can explicitly change an existing update, as in
`edit_route`. Existing tests permit only the generated constructor edits.
The manifest, file order, declaration identities and ordered test paths
and names must survive.

The planner queries [ocontext03](../ocontext03/context03.py) for the typed
declaration, references, direct and transitive consumers, effects and
affected tests. [sites.oil](sites.oil) reads the same ordered files with
the Oil indexer and checks the session digest. It locates the final field
type and distinguishes positional constructors, labeled constructors and
updates. The call list must agree with the context by owner and byte.
Insertion after the final argument preserves evaluation order, trailing
commas, strings, comments and original line endings. A callback call with
the record's spelling is ambiguous. A binding named `none` anywhere in a
function with a full constructor also causes refusal, even in a disjoint
scope. The planner checks again after the explicit edits.

## Plan and receipts

Every command except `--help` emits one JSON line. A successful plan has
`schema: "oil.migrate.plan.v1"`, `ok: true` and these fields.

| Field | Contents |
| --- | --- |
| `policy` | Complete input policy |
| `impact` | Original `oil.project.context.v1` impact query, with source samples disabled |
| `sites` | Ordered `{owner,start,form}` rows. Resolve the owner ID through `transaction.before.declarations`. Each start is a zero-based file-local UTF-8 byte. |
| `transaction` | Complete [otransaction reply](../otransaction/contract.schema.json) with both snapshots, ordered files and SHA-256 digests, declarations, test identities, authorized effects, edits, both lock texts, host image hashes and the inverse request |
| `diff` | Unified source and lock diff for review. The transaction carries the exact byte spans. |
| `checks` | Host target, compiler filename and SHA-256, flags, execution timeout in seconds and validated suites |
| `invalidation` | Full `oinvalidate project before after` JSON from isolated copies when `bootstrap/tools/oinvalidate/oinvalidate` is installed. Otherwise `null` records that BUILD-2 evidence is unavailable. |

`plan` runs [otransaction](../otransaction/) on private locked snapshots.
By default both full suites must pass with `--must-use --strict-borrows` and a
five-second test execution timeout. Both host images must build and
inverse replay must succeed. `validate` and `apply` regenerate the plan
and compare every field. `rollback` first validates the inverse against
the migrated project, regenerates the forward plan from the privately
restored tree and compares both image hashes and both sets of source
and lock bytes. Preserve the compiler, tools and host for rollback.

Use `omigrate plan PROJECT --checked` to require
[`--checked`](../../tests/helper-lifetimes/) on both full suites and host
builds. The plan records `["--checked"]` in `checks.flags` and the
transaction and inverse request retain that policy. Validation, apply and
rollback replay the saved policy automatically. Append `--checked` to
those commands to reject a plan made with the default policy. Their
successful checked receipts include `"flags":["--checked"]`.

Successful validation, apply and rollback return `oil.migrate.report.v1`
with `ok`, `command`, `target`, `planSha256`, `before` and `after` snapshot
digests, `images`, `tests` and `changed` paths in publication order.
Rollback reports the reverse direction. Validation reports proposed
changes only. The plan digest covers compact sorted-key UTF-8 JSON with
no ASCII escaping or final LF. Save the plan alongside the receipts.
APP-5 can attach its client and replay observations to this digest and
the appropriate artifact SHA-256. A passing project suite alone cannot
establish the intended behavior.

## Locking and recovery

All commands take a nonblocking advisory `flock` on the project directory.
Planning and validation share the lock. Apply, rollback and recovery take
it exclusively. Participating readers must hold the shared lock and
refuse a pending journal. Ordinary editors and other tools can observe
individual file renames. Keep unrelated writers away during publication.

Reserve `.omigrate/` in the project root. Use regular files without symlinks
or hard links on a single filesystem supporting atomic rename and file and
directory `fsync`. Publication rechecks every input, saves a checksummed
undo journal with original bytes, modes and candidate hashes, then replaces
each changed file through a synced staging file. `Oil.lock` is last.
The writer verifies the result and removes the pending journal to commit.
Replacement preserves permission bits. Inode numbers, timestamps, ownership
and extended attributes are outside this contract.

On an ordinary write failure the driver attempts immediate recovery.
After an interruption run the following command before resuming work.

```sh
"$migrate" recover "$work/app"
```

Recovery needs neither the plan nor a working project compiler. It verifies
all saved paths, the project directory identity and the observed bytes
before restoring any file. A pending journal rolls back to the start of
the interrupted command, including an interrupted rollback. A repeat
after cleanup returns an empty `restored` list. An interruption after
commit leaves the published version intact. Compare the lock with the
plan if the receipt was lost.

Failures exit 2 with `ok: false` and `error.code` and `error.message`.
Wait for the holder on `busy`. Run recovery on `recovery_required`.
For `conflict` or `journal`, preserve the journal and reconcile unexpected
bytes before retrying. Check the project lock on `lock`. Replan on
`stale_snapshot` or `plan_changed`. Resolve `ambiguous_caller`,
`ambiguous_none`, `test_edit`, `effects` or a transaction refusal before
retrying. No command silently rewrites a stale policy.

## Verification

```sh
out=$(mktemp -d)
bootstrap/tools/omigrate/verify.sh "$out/evidence"
```

The optional destination must be new. It receives the complete
`plan.json` and an `oil.migrate.verification.v1` `report.json`.
The [recorded run](report-linux-x64.json) used the
[v0.2.0 Linux x64 seed](../../../docs/releases/v0.2.0.md) in checkout
`6471922a2cad95f108016ba172f5f6c51d0490d0` plus this tool, before BUILD-2
was present. Set `QEMU_AARCH64` or `QEMU_X86_64` to execute the other Linux
target. The native host runs the migration driver and project suites.
The verifier also runs the Oil site helper, both application images and
[an independent observer](observe.oil) on each enabled target. The observer
compiles against the migrated model and editor outside the editable suite.
A Python model checks every printed state and typed error. A deliberately
wrong cap passes all four original tests and fails this comparison.

The verifier also checks generic constructors, CRLF and UTF-8 positions,
same-named private functions, changed effects, stale and moved tests,
plan tampering, ambiguous calls, writer exclusion and a corrupt journal.
It sends `SIGKILL` at journal publication and after each file replacement,
interrupts recovery and rollback, tries an intervening edit and compares
the complete restored tree. These are process-interruption tests.
Power loss and noncooperating concurrent writers remain outside the
tested guarantees.
