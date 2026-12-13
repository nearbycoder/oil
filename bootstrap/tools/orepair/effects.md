# Repair missing effects across packages

Adding `print` inside a private helper can force every caller to declare
`stdout`. The [checkout driver](orepair) takes the intended body edit,
infers the missing effects and proposes a single reversible transaction.
Start from a locked, passing application. Leave the original sources in
place until you review the plan. The [native call repair tool](README.md)
continues to accept individual compiler diagnostics.

## Trace parcel dispatch

Run from the checkout root with Bash, Python 3.8+ and the matching seed.
Use trusted applications and policies. **Planning, validation, apply and
rollback execute project tests on the host without a sandbox.** Keep
`OCHANGE_DIR` private, outside the project and on an executable filesystem.

```sh
set -eu
demo=bootstrap/tools/orepair
repair="$demo/orepair"
work=$(mktemp -d)
export OCHANGE_DIR="$work/store"
app="$work/shipping"
cp -R "$demo/shipping" "$app"
read_field() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }

"$repair" inspect "$app" > "$work/info"
before=$(read_field snapshot < "$work/info")
"$repair" page "$app" "$before" impact routing::vendor/routing.oil::allocate
"$repair" plan "$app" "$before" --checked < "$demo/trace.json" > "$work/plan"
cat "$work/plan"
key=$(read_field planSha256 < "$work/plan")
after=$(read_field after < "$work/plan")
"$repair" show "$key" diff --budget 8192 |
    python3 -c 'import json,sys; p=json.load(sys.stdin); assert p["next"] is None; print(p["text"], end="")'
for view in effects witnesses tests inverse checks; do
    "$repair" show "$key" "$view" --budget 8192
done
"$repair" validate "$app" "$before" "$key" --checked
```

[The policy](trace.json) changes one expression in
[`vendor/routing.oil`](shipping/vendor/routing.oil). The five edits include
four new `stdout` grants. Follow the witnesses from `main` through
`send_parcel`, `confirm_route` and the routing package's `allocate` to
`print`. Check the retained `native` grants, the unchanged private
`allocate` in [dispatch](shipping/vendor/dispatch.oil), the new lock and
the inverse. All three pure tests run even though none calls the edited
functions. Check the actual output separately.

After review, approve the specific effect and plan in the same shell.

```sh
"$repair" apply "$app" "$before" "$key" --checked --approve-effects stdout
bootstrap/tools/oproject/oproject build "$app" --checked -o "$work/ship"
"$work/ship" > "$work/actual"
printf '102\n107\n' > "$work/expected"
diff -u "$work/expected" "$work/actual"
"$repair" rollback "$app" "$after" "$key" --checked
diff -ru "$demo/shipping" "$app"
```

Both diffs should be empty. Keep the plan directory until you have
finished any rollback. The saved evidence contains source text.

## Policy and approval

The UTF-8 JSON policy has exactly three keys. Use
`"schema":"oil.repair.effects.v1"`, a nonblank `reason` and a nonempty
`changes` array. Each change specifies exactly `file` (project-relative
path), `name` (function), `old` and `new` (literal text). Each nonempty
`old` must occur exactly once in the original declaration and lie inside
its body. All coordinates refer to the original locked snapshot. Edits
must be disjoint and cannot target runnable tests or signatures.

The planner uses [ochange](../ochange/) for locked context and exact
replacements, then runs [oeffects](../oeffects/) on the draft in compiler
order. It checks header positions against the original index, accounting
for UTF-8 byte differences from earlier edits. It adds only missing
effects, preserving existing grants and their order. It refuses a new
effect on a runnable test because the test would leave the suite.
A change that needs no new grant returns `no_repair`. Use
[`ochange plan`](../ochange/#plan-your-own-edit) for ordinary edits.

`--approve-effects` takes the exact union of newly declared effects in
the selected plan. Supply each name once, separated by commas without
spaces. For example, `--approve-effects stdout,args` accepts a plan adding
both grants. Review the full diff for changed uses of existing permissions
and the effect list for every affected function, including vendored code.
The plan digest identifies the exact proposal. Approval by effect name
alone cannot select a plan.

## Evidence, guards and limits

- `inspect`, `page` and `diagnostic` use the [ochange interface](../ochange/#ask-for-one-view).
  `show PLAN_SHA256 VIEW` supports the same saved views plus `witnesses`.
  Repeat with `--cursor NEXT` while `next` is non-null. Budgets cover the
  entire reply in bytes, including LF. The default is 1,024 bytes.
- `show ... repairs` contains exact replacements against the original.
  `inverse` and `witnesses` address the repaired snapshot. File indices
  follow compiler order. Offsets count UTF-8 bytes from zero, with
  exclusive ends. Follow each effect through `via` by `call`, using
  `callFile` for private callees, until reaching a `builtin`. A deferred
  handler can also provide `runByte`. The analysis records one witness per
  effect and shares common call paths.
- [otransaction](../otransaction/) checks the original and candidate on
  private copies. It runs both full nonempty suites with a five-second
  timeout each, then verifies the image hashes and inverse. The repaired
  project must retain every test path, name and declaration byte. The
  planner reruns inference on the candidate. `--checked` applies to both
  suites and builds. The default is `--must-use --strict-borrows`.
  Replay retains the saved flags. Asking for `--checked` on a weaker
  plan returns `flags`.
- Validation and apply regenerate the evidence before publication.
  Rollback validates the inverse, privately restores the original and
  regenerates the forward plan. Both trees and both image hashes must
  agree. Keep the seed, analyzer and checkout stable through rollback.
  The checks include the SHA-256 of the compiled analyzer. Keep other
  writers away. Publication uses the [omigrate
  journal](../omigrate/#locking-and-recovery). After interruption use
  `bootstrap/tools/omigrate/omigrate recover PROJECT`.
- `plan`, `validate`, `apply` and `rollback` emit one
  `oil.repair.effects.reply.v1` JSON line. Exit 0 indicates success.
  Exit 2 includes `error.code`. When present, use
  `orepair diagnostic DIAGNOSTIC_SHA256` for details. Inspect the lock on
  `lock`, reacquire the snapshot on `stale_snapshot` and review a fresh
  plan on `report_changed` or `plan_changed`.
- The checkout driver's dependencies support Linux x64, Linux ARM64 and
  Apple silicon. Use a complete locked application with `main`, up to
  2 MiB of combined source and at most 16,384 total edits. The
  [effect analyzer's limits](../oeffects/#limits-and-verification) apply.
  Inference follows body requirements. A new call to a function with
  unused grants can require an additional declaration that inference
  misses. The compiler rejects such an incomplete proposal. External
  callers are outside this transaction.

Run [verify.sh](verify.sh) for both driver modes. The
[project checks](verify_effects.py) reproduce the compiler's missing-effect
diagnostic, replay the proposed bytes independently, execute the original,
repaired and restored applications, and test rejected approvals, tampering,
stale snapshots, lost tests, failing tests, duplicate private names, CRLF
and multiple grants. A separate draft has a dynamic write during a loan.
The verifier checks that `--checked` refuses the draft and prevents replay
of its weaker plan. The project checks execute on the host.
