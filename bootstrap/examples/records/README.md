# Book a 24-seat shuttle

Each digit from 1 to 9 gives the size of one party, in arrival order.
The shuttle admits a party only if everyone in it fits. An empty argument
represents a trip with no requests.

In the default run, `87564`, the first three parties take 20 seats. The party of six
joins the waiting list and the last four passengers fill the shuttle.

[booking.oil](booking.oil) folds the requests into an immutable `Manifest`.
The guard on `size` proves that `reserve` receives 1 through 9 passengers.
The guard on `total` keeps the `booked` field within 0 through 24, so
[main.oil](main.oil) can safely subtract it from 24. An invalid digit
clears the `valid` flag and suppresses the passenger counts.

From the repository root, run the Rust reference with `oil` on your path.

```sh
example=bootstrap/examples/records
oil run "$example/main.oil" | diff -u "$example/stdout" -
oil run "$example/main.oil" -- 999    # 18 booked, 9 waiting, 6 seats available
oil run "$example/main.oil" -- 305    # Invalid party size
```

With a Linux compiler that supports records, set `OIL_SEED` to its path
and build the entry file. Its `use booking;` loads the sibling module.

```sh
out=$(mktemp -d)
"$OIL_SEED" build bootstrap/examples/records/main.oil -o "$out/shuttle"
"$out/shuttle" 87564
```

The [record conformance suite](../../tests/records/) checks the default
output, an empty trip, a waiting list and invalid arguments.
