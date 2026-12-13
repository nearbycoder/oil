# Rename fields and change enum variants with ochange

Use one `oil.change.refactor.v1` policy per [ochange](../ochange/) plan.
The [ticket desk](desk/) imports the gate model from a second package.
Both packages use `seat` and `Enter` for different things.

| Policy | What changes |
| --- | --- |
| [rename-field.json](rename-field.json) | `tickets::Pass` changes `seat` to `place` in the declaration, labeled constructors, updates and projections. Positional arguments, the parameter in `Pass(place: seat, ..ticket)` and `Display.seat` stay intact. |
| [rename-variant.json](rename-variant.json) | `tickets::Admission` changes `Enter` to `Arrive` in its declaration, constructors and match patterns, including guarded arms. `Key.Enter` stays intact. |
| [add-variant.json](add-variant.json) | `tickets::Admission` gains `Reenter(Pass)`. Each match handles re-entry using the same arms as entry. Existing callers continue to construct their original tags. |

## Try the new tag

Run from the checkout root with Bash and Python 3.8+ on Linux x64,
Linux ARM64 or Apple silicon. Use trusted inputs. Planning and validation
execute the project's full tests on the host. Keep the private report
directory until rollback is complete.

```sh
set -eu
demo=bootstrap/tools/ovariant
c=bootstrap/tools/ochange/ochange
work=$(mktemp -d)
export OCHANGE_DIR="$work/reports"
app="$work/desk"
cp -R "$demo/desk" "$app"
read_member() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
"$c" inspect "$app" > "$work/info"
before=$(read_member snapshot < "$work/info")
"$c" page "$app" "$before" refs tickets::Admission --budget 8192
"$c" plan "$app" "$before" < "$demo/add-variant.json" > "$work/proposal"
key=$(read_member planSha256 < "$work/proposal")
after=$(read_member after < "$work/proposal")
"$c" show "$key" affected
"$c" show "$key" diff --budget 8192 |
    python3 -c 'import json,sys; p=json.load(sys.stdin); assert p["next"] is None; print(p["text"],end="")'
"$c" show "$key" inverse --budget 8192
```

Review the added declaration, guards, nested matches and lock. For larger
projects, continue each page with `--cursor NEXT` until `next` is null.
After review, run a separate [observer](observe.oil) to construct the new
tag. The existing three tests still use the old tags.

```sh
"$c" validate "$app" "$before" "$key"
"$c" apply "$app" "$before" "$key"
seed=bootstrap/seeds/oil-$(read_member target < "$work/info")
sources=("$app/vendor/tickets/gate.oil" "$app/src/desk.oil" "$demo/observe.oil")
flags=(--must-use --strict-borrows)
"$seed" check --json --all "${flags[@]}" "${sources[@]}"
"$seed" build "${flags[@]}" "${sources[@]}" -o "$work/observer"
"$work/observer"
"$c" rollback "$app" "$after" "$key"
diff -ru "$demo/desk" "$app"
```

Expect `99 2 42 50 1 9 10 5 17 0` on separate lines, then an empty diff.
The observer's fee checks cover both the selected guard and its wildcard
fallback. Its pairs exercise re-entry on either or both sides.

## Policy and limits

All three operations require `target`, a nonblank `reason` and
`allowApiChange: true`. Use a package-qualified record or enum as the
target. Renames require `old` and `new`. The [index](../oindex/) checks
for unresolved receivers and conflicts. Every edit must agree with the
member definition and [project references](../ocontext03/) in the checked
snapshot. The edit may reach a vendored module or a test.
After validation the planner indexes the candidate again to check member
order, types and resolved references. A rejected request can include
`error.repair` with a policy field and a view to inspect before retrying.

For `addVariant`, supply `new`, `like` and `"wildcards": "preserve"`.
Choose an existing variant in the same enum for `like`. The planner appends
the new tag with that payload type, preserving all existing tag numbers.
[Oil's scanner](arms.oil) identifies complete arms. The planner copies each
explicit arm of the chosen variant, including its binding, guard and body,
and substitutes the new pattern name. Copies retain the order of guards
and the same fallback behavior. A match that handles the chosen variant
only through `_` needs no edits. Constructors inside copied bodies keep
their original tags. Review those choices before using the new variant.

For a [generic enum](../../tests/native-enums/), target the declaration
by its package and name. One plan covers every instance. In
[queue.oil](queue.oil), adding `Available` like `Value` appends
`Available(V)`. Both the numeric and boolean matches receive an arm
with their own payload type. Adding `Pending` like `Empty` instead
appends a tag without parentheses. The planner keeps explicit type
arguments and the original `.` or `::` separator on each copied arm.
Renaming `Queue.Empty` leaves `Light.Empty` unchanged. The candidate
must preserve the declared type parameters in order.

An enum accepts eight tags. Deeply nested matches can multiply the copied
source. The planner bounds the expanded project at 2 MiB and the transaction
at 16,384 edits. Compiler, index and transaction limits still apply.
The policy cannot choose a different payload or supply custom arm bodies.

Run `bootstrap/tools/ovariant/verify.sh` for all three plans, independent
program output checks, exact rollback and refusals. It also exercises
`--checked` with three levels of nested patterns, CRLF input, guarded
payload-free tags and a constructor inside a copied arm.
