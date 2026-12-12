# A stock counter in two Oil packages

[Oil.pack](Oil.pack) declares an application and a vendored stock
library. [order.oil](vendor/stock/order.oil) returns an `Order` with
the remaining quantity or a shortfall. [receipt.oil](src/receipt.oil)
turns either variant into a record. [main.oil](src/main.oil) imports
that sibling, takes eight items from twenty and prints the receipt.

Run these commands at the repository root on Linux x64, Linux ARM64 or Apple silicon.

```bash
set -euo pipefail
oil=bootstrap/tools/oproject/oproject
dir=bootstrap/examples/project
out=$(mktemp -d)
"$oil" check "$dir"
"$oil" test "$dir"
"$oil" build "$dir" -o "$out/counter"
"$out/counter"
```

Expect three passing tests in dependency order and `Remaining stock: 12`.
To try a failure, run `cp -R "$dir" "$out/project"` and change the
expected value in `test_remaining` in the copy. A normal check rejects
the stale lock. Run `"$oil" test --unlocked "$out/project"` to see
`E081` at the test name in the last row.
See [oproject](../../tools/oproject/) for the lock update and
machine-readable report formats.
