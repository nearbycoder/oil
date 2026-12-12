#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if (( $# > 1 )) || [[ $# == 1 && $1 != --stress ]]; then
    echo 'usage: verify.sh [--stress]' >&2
    exit 2
fi
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac

d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
seed="../../seeds/oil-$host"
other=("$emulator" "../../seeds/oil-$guest")
flags=(--strict-borrows --must-use)
tests=(tests/contracts.oil tests/exhaustive.oil tests/boundaries.oil)

build() {
    local name=$1 target=$2
    shift 2
    local file="$d/$name-$target"
    "$seed" build "${flags[@]}" --map "$file.map" bitset.oil "$@" -o "$file" --target "$target"
    if [[ -n $emulator ]]; then
        "${other[@]}" build "${flags[@]}" --map "$file.cross.map" bitset.oil "$@" \
            -o "$file.cross" --target "$target"
        cmp "$file" "$file.cross"
        cmp "$file.map" "$file.cross.map"
    fi
}

reject() {
    local source=$1 diagnostic=$2 status=0
    shift 2
    echo "$source" > "$d/reject.oil"
    "$@" check "${flags[@]}" --json bitset.oil "$d/reject.oil" > "$d/log" || status=$?
    [[ $status == 2 ]]
    grep -Fq 'reject.oil"' "$d/log"
    grep -Fq "\"message\":\"$diagnostic" "$d/log"
}

check_calls() {
    "$@" check "${flags[@]}" ../collections/{arena,bitset}.oil bitset.oil "${tests[@]}"
    reject 'fn main()->unit{let r=bitmap_first(packed_slice(0,1),BitSet(0,8));}' \
        'missing effect' "$@"
    reject 'fn main()->unit needs{native}{borrow s=packed_slice(0,1);let r=bitmap_set(s,BitSet(0,8),0);}' \
        'borrowed slice requires borrow parameter' "$@"
    reject 'fn main()->unit needs{native}{let s=packed_slice(0,1);borrow t=s;let r=bitmap_toggle(s,BitSet(0,8),0);}' \
        'cannot pass borrowed source to mutable parameter' "$@"
    reject 'fn main()->unit needs{native}{let r:result=bitmap_get(packed_slice(0,1),BitSet(0,8),0);}' \
        'binding type mismatch' "$@"
    reject 'fn main()->unit needs{native}{let r=bitmap_clear(packed_slice(0,1),BitSet(0,8),0);}' \
        'discarded result' "$@"
}

bad_limit() {
    local status=0
    "${primes[@]}" "$@" > "$d/out" 2> "$d/err" || status=$?
    [[ $status == 2 && ! -s $d/out ]]
    echo 'usage: primes LIMIT (0..1000000)' | cmp - "$d/err"
}

check_calls "$seed"
if [[ -n $emulator ]]; then check_calls "${other[@]}"; fi

# Independent odd-only sieve for the entire example output.
python3 -IB - > "$d/expected" <<'PY'
limit = 1_000_000
odd = bytearray([1]) * (limit // 2)
for p in range(3, 1000, 2):
    if odd[p // 2]:
        start = p * p // 2
        odd[start::p] = bytes(len(odd[start::p]))
print(2)
for i in range(1, len(odd)):
    if odd[i]:
        print(2 * i + 1)
PY

for target in "$host" "$guest"; do
    build tests "$target" "${tests[@]}"
    build primes "$target" ../ascii.oil ../parse.oil primes.oil
    run=()
    if [[ $target != "$host" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set the guest emulator path to run it and compare both seeds."
            continue
        fi
        run=("$emulator")
    fi
    "${run[@]}" "$d/tests-$target" "$@" > "$d/out"
    cmp /dev/null "$d/out"
    primes=("${run[@]}" "$d/primes-$target")
    for limit in 0 1 2; do "${primes[@]}" "$limit" | cmp /dev/null -; done
    "${primes[@]}" 0000013 | cmp <(printf '%s\n' 2 3 5 7 11) -
    "${primes[@]}" 1000000 | cmp "$d/expected" -
    bad_limit
    bad_limit 1 2
    bad_limit ''
    bad_limit 1x
    bad_limit 1000001
    bad_limit 00000000
    echo "Verified bit sets, 87,381 ordered pairs and the prime sieve on $target."
    if [[ $# == 1 ]]; then echo "Verified full-workspace scans on $target."; fi
done
if [[ -n $emulator ]]; then echo 'Both seeds emitted identical images and maps per target.'; fi
