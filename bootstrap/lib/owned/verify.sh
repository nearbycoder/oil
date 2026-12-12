#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
sources=(table.oil owner.oil vector.oil)

verify_program() {
    local name=$1 target binary
    local -a run
    shift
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
            echo "Built $name for $guest. Set the emulator to run it and compare seeds."
            continue
        fi
        if [[ $name == unique ]]; then
            tests/unique.sh "${run[@]}"
        else
            "${run[@]}" </dev/null >"$d/output"
            cmp /dev/null "$d/output"
        fi
        echo "Verified $name on $target"
    done
}

verify_program misuse tests/check.oil tests/misuse.oil
verify_program finish tests/check.oil tests/finish.oil
verify_program limits tests/check.oil tests/limits.oil
verify_program owner_model tests/model_helpers.oil tests/owner_model.oil
verify_program vector_model tests/model_helpers.oil tests/vector_model.oil
verify_program unique examples/unique.oil

# Existing bundles above still build without the optional scope helpers.
sources+=(scope.oil)
verify_program scope tests/check.oil tests/scope.oil

# Check public signatures, capability declarations and argument types.
sed -nE '/^fn [a-z]/ { s/ \{[^{]*$//; p; }' "${sources[@]}" >"$d/api.txt"
diff -u api.txt "$d/api.txt"
reject_call() {
    local effect=$1 expression=$2 expected=$3 arch status
    local -a compiler
    printf 'fn main()->unit needs{%s}{let n=%s;}\n' "$effect" "$expression" >"$d/bad.oil"
    for arch in "$host" "$guest"; do
        if [[ $arch == "$host" ]]; then
            compiler=("../../seeds/oil-$host")
        elif [[ -n $emulator ]]; then
            compiler=("$emulator" "../../seeds/oil-$guest")
        else
            continue
        fi
        status=0
        "${compiler[@]}" check --json "${sources[@]}" "$d/bad.oil" >"$d/check" || status=$?
        if [[ $status != 2 ]] || ! grep -Fq "\"message\":\"$expected\"" "$d/check" ||
           ! grep -Fq 'bad.oil"' "$d/check"; then
            echo "Unexpected compiler response for $expression on $arch" >&2
            cat "$d/check" >&2
            exit 1
        fi
    done
}
reject_call stdout 'own_new(0,100,3)' 'missing effect'
reject_call stdout 'own_borrow_mut(0,0)' 'missing effect'
reject_call stdout 'own_finish(0,0,ok(1))' 'missing effect'
reject_call stdout 'own_scope_new(0)' 'missing effect'
reject_call stdout 'own_scope_borrow(0,0,0)' 'missing effect'
reject_call stdout 'own_scope_borrow_mut(0,0,0)' 'missing effect'
reject_call stdout 'own_scope_finish(0,0,ok(1))' 'missing effect'
reject_call stdout 'ovec_at(0,0,0)' 'missing effect'
reject_call native 'own_alloc(own_new(0,100,3),1)' 'invalid arguments'
reject_call native 'ovec_push(0,0,false)' 'invalid arguments'
reject_call native 'own_end(0)' 'invalid arguments'
reject_call native 'own_finish(0,0,1)' 'invalid arguments'
reject_call native 'own_scope_borrow(0,own_scope_new(0),0)' 'invalid arguments'
reject_call native 'own_scope_finish(0,0,1)' 'invalid arguments'
echo 'Verified public signatures, effects and argument checks'
