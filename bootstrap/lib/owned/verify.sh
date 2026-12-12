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
seed="../../seeds/oil-$host"
other=("$emulator" "../../seeds/oil-$guest")
flags=(--strict-borrows --must-use)
sources=(table.oil owner.oil vector.oil)

verify_program() {
    local name=$1 target binary fault='' status
    local -a run
    shift
    if [[ $1 == --fault ]]; then fault=$2; shift 2; fi
    "$seed" check "${flags[@]}" "$@"
    if [[ -n $emulator ]]; then "${other[@]}" check "${flags[@]}" "$@"; fi
    for target in "$host" "$guest"; do
        binary="$d/$name-$target"
        "$seed" build "${flags[@]}" --map "$binary.map" "$@" -o "$binary" --target "$target"
        test -s "$binary.map"
        if [[ -n $emulator ]]; then
            "${other[@]}" build "${flags[@]}" --map "$binary-cross.map" "$@" \
                -o "$binary-cross" --target "$target"
            cmp "$binary" "$binary-cross"
            cmp "$binary.map" "$binary-cross.map"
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
        elif [[ -n $fault ]]; then
            status=0
            "${run[@]}" </dev/null >"$d/output" 2>"$d/error" || status=$?
            if [[ $status != 2 || -s $d/output ]] || ! cmp -s <(printf '%s\n' "$fault") "$d/error"; then
                echo "Expected $name to fail with '$fault' on $target (exit $status)" >&2
                cat "$d/error" >&2
                exit 1
            fi
        else
            "${run[@]}" </dev/null >"$d/output"
            cmp /dev/null "$d/output"
        fi
        echo "Verified $name on $target"
    done
}

verify_program misuse "${sources[@]}" tests/check.oil tests/misuse.oil
verify_program finish "${sources[@]}" tests/check.oil tests/finish.oil
verify_program limits "${sources[@]}" tests/check.oil tests/limits.oil
verify_program owner_model "${sources[@]}" tests/model_helpers.oil tests/owner_model.oil
verify_program vector_model "${sources[@]}" tests/model_helpers.oil tests/vector_model.oil
verify_program unique "${sources[@]}" examples/unique.oil

# Existing bundles above still build without the optional scope helpers.
sources+=(scope.oil)
verify_program scope "${sources[@]}" tests/check.oil tests/scope.oil

# Each mutation must still compile and trip the intended runtime assertion.
mutate_finish() {
    local name=$1 edit=$2 fault=$3
    sed "$edit" owner.oil >"$d/$name.oil"
    verify_program "$name" --fault "$fault" table.oil "$d/$name.oil" vector.oil \
        tests/check.oil tests/finish.oil
}
mutate_finish truncate-ok \
    's/try first; ok(value)/try first; ok(value \& 9223372036854775807)/' 'wrong value 1'
mutate_finish truncate-err \
    's/try first; err(code)/try first; err(code \& 9223372036854775807)/' 'wrong error 1'
mutate_finish skip-end 's/own_end(t, loan), outcome/ok(0), outcome/' 'unexpected error 6'
mutate_finish prefer-operation \
    's/let done = try first; err(code)/match first { ok(n) { err(code) } err(e) { err(code) } }/' 'wrong error 5'
sed 's/_own_first_error(first, own_end(t, loan))/let prior = try first; own_end(t, loan)/' \
    scope.oil >"$d/stop-early.oil"
verify_program stop-early --fault 'unexpected success 0' table.oil owner.oil vector.oil \
    "$d/stop-early.oil" tests/check.oil tests/scope.oil

# Check public signatures, capability declarations and argument types.
sed -nE '/^fn [a-z]/ { s/ \{[^{]*$//; p; }' "${sources[@]}" >"$d/api.txt"
diff -u api.txt "$d/api.txt"
reject_source() {
    local source=$1 expected=$2 arch status
    local -a compiler
    printf '%s\n' "$source" >"$d/bad.oil"
    for arch in "$host" "$guest"; do
        if [[ $arch == "$host" ]]; then
            compiler=("$seed")
        elif [[ -n $emulator ]]; then
            compiler=("${other[@]}")
        else
            continue
        fi
        status=0
        "${compiler[@]}" check "${flags[@]}" --json "${sources[@]}" "$d/bad.oil" >"$d/check" || status=$?
        if [[ $status != 2 ]] || ! grep -Fq "\"message\":\"$expected\"" "$d/check" ||
           ! grep -Fq 'bad.oil"' "$d/check"; then
            echo "Unexpected compiler response for $source on $arch" >&2
            cat "$d/check" >&2
            exit 1
        fi
    done
}
reject_call() {
    reject_source "fn main()->unit needs{$1}{let n=$2;}" "$3"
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

# Exercise both optional checks. A failed try used to skip the outcome read.
discarded='discarded result (use it on every path or bind with let _discard_REASON)'
reject_call native 'own_finish(0,0,ok(1))' "$discarded"
reject_call native 'own_scope_finish(0,0,err(5))' "$discarded"
reject_source 'fn bad(t:u64,loan:u64,outcome:result)->result needs{native}{
    let ended=try own_end(t,loan); outcome
} fn main()->unit{}' "$discarded"
reject_source 'fn bad(t:u64,loan:u64,s:slice)->result needs{native}{
    borrow view=s; own_finish(t,loan,slice_put(s,0,1))
} fn main()->unit{}' 'cannot write to slice while borrowed'
echo 'Verified public signatures, effects, argument types, strict borrows and result use'
if [[ -n $emulator ]]; then echo 'Both seeds produced identical images and maps per target.'; fi
