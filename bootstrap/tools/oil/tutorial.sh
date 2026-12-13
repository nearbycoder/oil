#!/usr/bin/env bash
# Build an offline checkout with two libraries sharing one tax calculation.
set -euo pipefail
if [[ $# != 1 ]]; then
    echo "usage: bootstrap/tools/oil/tutorial.sh NEW_DIRECTORY" >&2
    exit 2
fi
oil="$(cd -- "$(dirname -- "$0")" && pwd)/oil"
mkdir -- "$1"
cd -- "$1"
store="$PWD/store"
get_sha() {
    python3 -c 'import json,sys; print(json.load(sys.stdin)["sha256"])' < "$1"
}
library() {
    mkdir "$1"
    printf 'root %s\npackage %s\n  source %s.oil\n' "$1" "$1" "$1" > "$1/Oil.pack"
    cat > "$1/$1.oil"
    "$oil" lock "$1" > "$1/Oil.lock"
}
# Only use automatic approval in this fresh example. Review real plans.
add() {
    "$oil" resolve "$@" --registry "$store" > "$1.plan"
    "$oil" add "$@" --registry "$store" --sha256 "$(get_sha "$1.plan")"
}
publish() {
    "$oil" publish "$1" --version "$2" --registry "$store" > "$1-$2.json"
}

library rates <<'OIL'
fn sales_tax(cents: u64) -> u64 { cents / 10 }
fn test_tax() -> bool { sales_tax(500) == 50 }
OIL
publish rates 1.2.0
library invoice <<'OIL'
fn amount_due(cents: u64) -> u64 { wrap_add(cents, sales_tax(cents)) }
fn test_amount() -> bool { amount_due(500) == 550 }
OIL
add invoice 'rates@^1.2.0'
publish invoice 1.0.0
library rebate <<'OIL'
// The first 50 cents are nonrefundable.
fn refund(cents: u64) -> u64 {
    if cents <= 50 { 0 } else {
        let eligible = wrap_sub(cents, 50);
        wrap_add(eligible, sales_tax(eligible))
    }
}
fn test_refund() -> bool { refund(150) == 110 && refund(50) == 0 }
OIL
add rebate 'rates@~1.2.0'
publish rebate 1.0.0

"$oil" new checkout --template cli
cat > checkout/src/main.oil <<'OIL'
fn balance(cents: u64) -> u64 {
    let due = amount_due(cents);
    let credit = refund(150);
    if due >= credit { wrap_sub(due, credit) } else { 0 }
}
fn test_balance() -> bool { balance(500) == 440 && balance(0) == 0 }
fn main() -> unit needs { stdout } { print(balance(505)) }
OIL
"$oil" lock checkout > checkout.lock
mv checkout.lock checkout/Oil.lock
add checkout 'invoice@^1.0.0' 'rebate@1.*'
"$oil" graph checkout
"$oil" package checkout --smoke -o first.tar.gz > first.json
"$oil" deploy first.tar.gz --prefix local --sha256 "$(get_sha first.json)"
local/bin/app

# Round the final half-cent up without adding to a potentially full u64.
cat > rates/rates.oil <<'OIL'
fn sales_tax(cents: u64) -> u64 {
    if cents % 10 >= 5 { wrap_add(cents / 10, 1) } else { cents / 10 }
}
fn test_tax() -> bool { sales_tax(500) == 50 }
fn test_half_cent() -> bool { sales_tax(505) == 51 }
OIL
"$oil" lock rates > rates.lock
mv rates.lock rates/Oil.lock
publish rates 1.2.1
"$oil" registry rates --registry "$store"

# Restore exactly what was reviewed, even with a newer patch available.
mv checkout/vendor first-vendor
"$oil" install checkout --frozen --registry "$store"
diff -ru first-vendor checkout/vendor
"$oil" run checkout

"$oil" resolve checkout --registry "$store" > update.plan
cat update.plan
"$oil" update checkout --registry "$store" --sha256 "$(get_sha update.plan)"
"$oil" package checkout --smoke -o second.tar.gz > second.json
"$oil" deploy second.tar.gz --prefix local --sha256 "$(get_sha second.json)"
local/bin/app
"$oil" rollback app --prefix local
local/bin/app
