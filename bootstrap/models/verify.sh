#!/usr/bin/env bash
# Called by ../verify.sh with a rebuilt compiler, target and optional emulator.
set -euo pipefail
cd "$(dirname "$0")"
compiler=$1
target=$2
emulator=()
if [[ -n ${3:-} ]]; then emulator=("$3"); fi
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT

# Capture the status separately. A crash must never count as a found bug.
expect_status() {
    local expected=$1 status=0
    shift
    "${emulator[@]}" "$@" >"$d/out" 2>"$d/err" || status=$?
    if [[ $status != "$expected" ]]; then
        cat "$d/out" "$d/err" >&2
        echo "Expected $expected, got $status running $*" >&2
        exit 1
    fi
    if [[ $expected == 2 ]]; then
        test ! -s "$d/out" && test -s "$d/err" || exit 1
    else
        test ! -s "$d/err" || exit 1
    fi
}
build_model() {
    local name=$1
    shift
    expect_status 0 "$compiler" model "$@" -o "$d/$name" --target "$target"
}
reject_model() {
    local message=$1
    shift
    expect_status 2 "$compiler" model "$@" -o "$d/invalid" --target "$target"
    grep -Fq "$message" "$d/err"
    test ! -e "$d/invalid"
}

expect_status 0 "$compiler" check bug.oil counter.oil
build_model bug bug.oil counter.oil
build_model fixed fixed.oil counter.oil
build_model lease lease.oil
expect_status 1 "$d/bug" --seed 42
cp "$d/out" "$d/failure"
expect_status 1 "$d/bug" --steps 32 --runs 100 --seed 42
cmp "$d/out" "$d/failure"
token=oil1.Counter.01009000050101000017
original=oil1.Counter.0100500007000060100401009000050101000017
grep -Fq "\"originalReplay\":\"$original\",\"shrinkComplete\":true,\"replay\":\"$token\"" "$d/out"
grep -Fq '"runs":2,"checkedSteps":40' "$d/out"
grep -Fq '"observed":"1","expected":"2"}],"failure":"mismatch"}' "$d/out"
expect_status 1 "$d/bug" --replay "$original"
grep -Fq '"checkedSteps":8' "$d/out"
expect_status 1 "$d/bug" --replay "$token"
grep -Fq '"checkedSteps":4' "$d/out"
# The shortened trace and reason must be byte-identical when replayed.
sed 's/.*"trace"://' "$d/failure" >"$d/expected"
sed 's/.*"trace"://' "$d/out" | cmp "$d/expected" -
for i in 0 5 10 15; do
    events=${token##*.}
    expect_status 0 "$d/bug" --replay "oil1.Counter.${events:0:i}${events:i+5}"
done
expect_status 0 "$d/fixed" --replay "$token"
grep -Fq '"observed":"2","expected":"2"}]}' "$d/out"
expect_status 0 "$d/fixed"
grep -Fxq '{"schema":"oil.model.v1","model":"Counter","ok":true,"runs":100,"checkedSteps":3200,"seed":"1","stepsPerRun":32}' "$d/out"

# The service receives fake time. An active owner at tick 9 gives way at tick 10.
expect_status 0 "$d/lease" --replay oil1.Lease.000000100902001
grep -Fq '"time":9,"actor":1,"action":0,"state":"41"' "$d/out"
grep -Fq '"time":10,"actor":2,"action":0,"state":"83"' "$d/out"
expect_status 0 "$d/lease" --seed 18446744073709551615 --steps 256 --runs 2
grep -Fq '"checkedSteps":512,"seed":"18446744073709551615"' "$d/out"

# Check a failure before event zero and preserve the empty replay on repair.
sed 's/initial 0;/initial 4;/' lease.oil >"$d/bad-initial.oil"
build_model initial "$d/bad-initial.oil"
expect_status 1 "$d/initial"
grep -Fq '"checkedSteps":0' "$d/out"
grep -Fq '"replay":"oil1.Lease."' "$d/out"
grep -Fq '"failure":"invariant"' "$d/out"
expect_status 1 "$d/initial" --replay oil1.Lease.
expect_status 0 "$d/lease" --replay oil1.Lease.

# A normal build with a model preserves the application's entry point and image.
printf '%s\n' 'fn main() -> unit needs { stdout } { print("application") }' >"$d/app.oil"
# Use the same functions in both builds, with and without the final declaration.
sed '/^model /,$d' counter.oil >"$d/functions.oil"
expect_status 0 "$compiler" build "$d/app.oil" bug.oil "$d/functions.oil" -o "$d/base" --target "$target"
expect_status 0 "$compiler" build "$d/app.oil" bug.oil counter.oil -o "$d/app" --target "$target"
cmp "$d/base" "$d/app"
expect_status 0 "$d/app"
grep -Fxq application "$d/out"
build_model app-model "$d/app.oil" bug.oil counter.oil
expect_status 1 "$d/app-model" --seed 42
cmp "$d/out" "$d/failure"

reject_model 'missing model' "$d/app.oil"
reject_model 'model must be the last declaration' bug.oil counter.oil "$d/app.oil"
sed 's/step update;/step valid;/' counter.oil >"$d/bad-step.oil"
reject_model 'wrong model callback signature' fixed.oil "$d/bad-step.oil"
sed 's/actions 2;/actions 0;/' counter.oil >"$d/zero.oil"
reject_model 'expected count' fixed.oil "$d/zero.oil"
sed 's/actors 2;/actors 101;/' counter.oil >"$d/large.oil"
reject_model 'expected count' fixed.oil "$d/large.oil"
sed 's/fn valid(state: u64) -> bool {/fn valid(state: u64) -> bool needs { native } { let seen = cell(0);/' counter.oil >"$d/native.oil"
reject_model 'model callback must be pure' fixed.oil "$d/native.oil"
sed 's/fn unexpired(lease: u64, now: u64) -> result {/fn unexpired(lease: u64, now: u64) -> result needs { args } { let arg_count = argc();/' lease.oil >"$d/impure.oil"
reject_model 'missing effect' "$d/impure.oil"

for token in '' oil2.Counter.00000 oil1.Another.00000 oil1.Counter.0 oil1.Counter.00A00 oil1.Counter.02000 oil1.Counter.00020; do
    expect_status 2 "$d/bug" --replay "$token"
done
printf -v oversized '%01285d' 0
expect_status 2 "$d/bug" --replay "oil1.Counter.$oversized"
expect_status 2 "$d/bug" --replay oil1.Counter. --seed 0
expect_status 2 "$d/bug" --steps 257
expect_status 2 "$d/bug" --steps 0
expect_status 2 "$d/bug" --runs 0
expect_status 2 "$d/bug" --runs 4097
expect_status 2 "$d/bug" --seed 18446744073709551616
expect_status 2 "$d/bug" --seed 0 --seed 1
expect_status 2 "$d/bug" --seed
expect_status 2 "$d/bug" --seed -1
expect_status 2 "$d/bug" --unknown 0
echo "Verified deterministic models, shrinking and replay on $target"
