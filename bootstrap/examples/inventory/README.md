# Reserve a pickup locker

The store starts with 12 units of SKU 4012. Ticket 602 reserves seven
units in locker 17. Collecting the order frees the locker and leaves five
units on the shelf.

From the repository root, run the locked project with
[oproject](../../tools/oproject/).

```bash
set -euo pipefail
oil=bootstrap/tools/oproject/oproject
project=bootstrap/examples/inventory
out=$(mktemp -d)
"$oil" check "$project"
"$oil" test "$project"
"$oil" build "$project" -o "$out/inventory"
"$out/inventory"
```

Expect five passing tests and these three snapshots.

```text
SKU 4012 locker 17 available 12 held 0
SKU 4012 locker 17 available 5 held 7
SKU 4012 locker 17 available 5 held 0
```

In [locker.oil](src/locker.oil), `opening_stock` names every field.
`reserve` checks that the locker is free and that the entire order fits
before moving units from `available` to `held`. At pickup, `collect` checks
the ticket and clears just two fields.

```oil
Inventory(held: 0, ticket: 0, ..stock)
```

The final `..stock` supplies the SKU, locker number and available count.
The original record stays unchanged. Ticket zero marks a free locker,
and the parameter ranges require a positive ticket and order size.

Both operations return `result<Inventory, PickupError>`. The `try` in
[main.oil](src/main.oil) skips collection if the reservation fails.
The pure tests cover taking the last unit, collecting without a second
deduction, a shortfall, an occupied locker and a mismatched ticket.
