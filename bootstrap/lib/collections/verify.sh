#!/usr/bin/env bash
# Build both targets on every host. An emulator also enables cross-seed checks.
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
sources=(arena.oil stack.oil deque.oil heap.oil table.oil bitset.oil order.oil fenwick.oil dsu.oil vector.oil)
tests=(
    tests/assert.oil tests/arena.oil tests/stack.oil tests/deque.oil
    tests/heap.oil tests/table.oil tests/bitset.oil tests/differential.oil tests/order.oil
    tests/fenwick.oil tests/dsu.oil tests/iheap.oil tests/vector.oil tests/main.oil
)
verify_program() {
    local name=$1 expected=$2 input=$3
    shift 3
    local -a run
    local target binary
    for target in "$host" "$guest"; do
        binary="$d/$name-$target"
        "../../seeds/oil-$host" build "${sources[@]}" "$@" -o "$binary" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" build "${sources[@]}" "$@" -o "$binary-cross" --target "$target"
            cmp "$binary" "$binary-cross"
        fi
        if [[ $target == "$host" ]]; then
            run=("$binary")
        elif [[ -n $emulator ]]; then
            run=("$emulator" "$binary")
        else
            echo "Compiled $guest. Set the guest emulator path to execute and compare builds."
            continue
        fi
        "${run[@]}" <"$input" >"$d/output"
        cmp "$expected" "$d/output"
        if [[ $name == frequency || $name == reverse ]]; then
            "${run[@]}" </dev/null >"$d/output"
            cmp /dev/null "$d/output"
        fi
        echo "Verified $name on $target"
    done
}
verify_program collections /dev/null /dev/null "${tests[@]}"
verify_program route examples/route.txt /dev/null examples/route.oil
verify_program spanning examples/spanning.txt /dev/null examples/spanning.oil
verify_program distances examples/distances.txt /dev/null examples/distances.oil
# Two full reads followed by a binary tail with ties across the top-five cutoff.
printf '%16384s\000\377\377helloz' '' >"$d/binary"
printf '32 16384\n108 2\n255 2\n0 1\n101 1\n' >"$d/counts"
verify_program frequency "$d/counts" "$d/binary" examples/frequency.oil
printf 'zyx\000abc\377123456789' >"$d/input"
printf '987654321\377cba\000xyz' >"$d/reversed"
verify_program reverse "$d/reversed" "$d/input" examples/reverse.oil

# Callers must declare effects, unpack result handles and pass checked types.
reject_caller() {
    local code=$1 diagnostic=$2 body=$3 status compiler
    local -a cmd
    printf '%s\n' "$body" >"$d/bad.oil"
    for compiler in "$host" "$guest"; do
        if [[ $compiler == "$host" ]]; then
            cmd=("../../seeds/oil-$host")
        elif [[ -n $emulator ]]; then
            cmd=("$emulator" "../../seeds/oil-$guest")
        else
            continue
        fi
        status=0
        "${cmd[@]}" check --json "${sources[@]}" "$d/bad.oil" >"$d/check" || status=$?
        if [[ $status != 2 ]] || ! grep -Fq "\"code\":\"$code\"" "$d/check" ||
           ! grep -Fq "\"message\":\"$diagnostic\"" "$d/check" || ! grep -Fq 'bad.oil"' "$d/check"; then
            echo "Expected $compiler to reject $body" >&2
            cat "$d/check" >&2
            exit 1
        fi
    done
}
reject_caller effect 'missing effect' 'fn main()->unit{let h=coll_arena(0,64);}'
reject_caller effect 'missing effect' 'fn main()->unit{let n=table_next(0,0);}'
reject_caller effect 'missing effect' 'fn main()->unit{let n=iheap_relax(0,1,2);}'
reject_caller effect 'missing effect' 'fn main()->unit{let n=vec_reserve(0,1,2);}'
for expr in 'stack_new(coll_arena(0,80),5)' 'map_put(0,4,false)' 'heap_push(0,4)' 'coll_space("abc")' \
    'vec_new(0,8,false)' 'vec_insert(0,1,ok(0))'; do
    reject_caller check 'invalid arguments' "fn main()->unit needs{native}{let v=$expr;}"
done
echo 'Verified collection call diagnostics'

# Derive signatures from the same ordered sources used in each build.
sed -nE '/^fn [a-z]/ { s/ \{[^{]*$//; p; }' "${sources[@]}" >"$d/api.txt"
diff -u api.txt "$d/api.txt"
