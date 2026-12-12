#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
(cd ../.. && sha256sum -c SHA256SUMS)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-}; key=QEMU_AARCH64 ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-}; key=QEMU_X86_64 ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
# Keep the private Unix socket pathname below the runtime's 107-byte limit.
tmp=$(mktemp -d /tmp/oil-reactor.XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
sources=(../tasks/tasks.oil timers.oil scheduler.oil reader.oil writer.oil reactor.oil)

printf '%s\n' 'fn main() -> unit needs { native, local } { let event = reactor_step(0, 1); }' >"$tmp/no-clock.oil"
reject_missing_clock() {
    local status=0
    timeout 30 "$@" check --json "${sources[@]}" "$tmp/no-clock.oil" >"$tmp/check" || status=$?
    if [[ $status != 2 ]] || ! grep -Fq '"code":"effect"' "$tmp/check" ||
            ! grep -Fq 'no-clock.oil"' "$tmp/check"; then
        echo 'Expected a missing clock effect in no-clock.oil' >&2
        cat "$tmp/check" >&2
        exit 1
    fi
}
reject_missing_clock "../../seeds/oil-$host"
if [[ -n $emulator ]]; then reject_missing_clock "$emulator" "../../seeds/oil-$guest"; fi

# Both seeds must emit identical images for a given target.
build_program() {
    local target=$1 output=$2
    shift 2
    local args=(build "${sources[@]}" "$@")
    timeout 30 "../../seeds/oil-$host" "${args[@]}" -o "$output" --target "$target"
    if [[ -n $emulator ]]; then
        timeout 30 "$emulator" "../../seeds/oil-$guest" "${args[@]}" -o "$output-cross" --target "$target"
        cmp "$output" "$output-cross"
    fi
}

run_silent() {
    if ! timeout 30 "$@" >"$tmp/log" 2>&1 || [[ -s $tmp/log ]]; then
        echo "Failed silent test $*" >&2
        cat "$tmp/log" >&2
        exit 1
    fi
}

reject_example() {
    local status=0
    timeout 5 "$@" >"$tmp/stdout" 2>"$tmp/stderr" || status=$?
    if [[ $status != 2 || -s $tmp/stdout || ! -s $tmp/stderr ]]; then
        echo "Expected the example to reject $*" >&2
        cat "$tmp/stderr" >&2
        exit 1
    fi
}

for target in "$host" "$guest"; do
    build_program "$target" "$tmp/units-$target" test_units.oil
    build_program "$target" "$tmp/cancel-$target" test_cancel.oil
    build_program "$target" "$tmp/example-$target" ../ascii.oil ../parse.oil example.oil
    # Exercise each seed's own target image after the byte comparisons.
    image=$target
    runner=()
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set $key to run it and compare both seeds."
            continue
        fi
        image=$target-cross
        runner=("$emulator")
    fi
    run_silent "${runner[@]}" "$tmp/units-$image"
    run_silent "${runner[@]}" "$tmp/cancel-$image" "$tmp/cancel.sock"
    [[ ! -e $tmp/cancel.sock ]]
    example=("${runner[@]}" "$tmp/example-$image")
    reject_example "${example[@]}"
    reject_example "${example[@]}" "$tmp/invalid.sock" 1 0
    [[ ! -e $tmp/invalid.sock ]]
    printf 'keep\n' >"$tmp/occupied"
    reject_example "${example[@]}" "$tmp/occupied" 1 100
    printf 'keep\n' | cmp - "$tmp/occupied"
    python3 -B test_local.py "${example[@]}"
    echo "Verified reactor units, cancellation and local sockets on $target"
done
