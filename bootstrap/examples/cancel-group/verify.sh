#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
host_seed="../../seeds/oil-$host"
guest_seed="../../seeds/oil-$guest"
flags=(--strict-borrows --must-use)
sources=(../../lib/ascii.oil ../../lib/tasks/tasks.oil ../../lib/deadline/deadline.oil
         ../../lib/schedule/schedule.oil ../../lib/owned/{table,owner}.oil
         ../../lib/tasks/scope.oil ../../lib/schedule/scope.oil)

verify_program() {
    local name=$1 source=$2 fault=${3:-} target image status
    local -a runner
    for target in "$host" "$guest"; do
        image="$d/$name-$target"
        "$host_seed" build "${flags[@]}" --map "$image.map" "${sources[@]}" "$source" \
            -o "$image" --target "$target"
        test -s "$image.map"
        if [[ -n $emulator ]]; then
            "$emulator" "$guest_seed" build "${flags[@]}" --map "$image-cross.map" "${sources[@]}" \
                "$source" -o "$image-cross" --target "$target"
            cmp "$image" "$image-cross"
            cmp "$image.map" "$image-cross.map"
        fi
        runner=()
        if [[ $target == "$guest" ]]; then
            if [[ -z $emulator ]]; then
                echo "Built $name for $guest. Set the guest QEMU path to run it and compare both seeds."
                continue
            fi
            runner=("$emulator")
        fi
        status=0
        timeout 15 "${runner[@]}" "$image" </dev/null >"$d/out" 2>"$d/err" || status=$?
        if [[ -n $fault ]]; then
            if [[ $status != 2 ]] || ! cmp -s <(printf '%s\n' "$fault") "$d/err"; then
                echo "$name on $target exited $status, expected exit 2 and '$fault'" >&2
                cat "$d/err" >&2
                exit 1
            fi
            echo "Detected $name on $target"
        else
            if [[ $status != 0 || -s "$d/err" ]]; then
                echo "$target exited $status, expected success and empty stderr" >&2
                cat "$d/err" >&2
                exit 1
            fi
            diff -u expected.txt "$d/out"
            echo "Verified 26 joins and 49 handle retirements across five batches on $target"
        fi
    done
}

"$host_seed" check "${flags[@]}" "${sources[@]}" main.oil
if [[ -n $emulator ]]; then
    "$emulator" "$guest_seed" check "${flags[@]}" "${sources[@]}" main.oil
fi
verify_program cancel-group main.oil

# Change only temporary copies of the example. Each bug must compile with
# both policies, then trip its own runtime check even without the trace diff.
cp cleanup.oil "$d/cleanup.oil"
sed '/^ *sweep(s, table, 1);$/c\            if code != 3 { sweep(s, table, 1) };' main.oil >"$d/main.oil"
verify_program skipped-rollback "$d/main.oil" 'unjoined jobs 4'

cp main.oil "$d/main.oil"
sed '/let released = schedule_release(s, job);/c\    let released = if id == 1 && pass == 3 { ok(0) } else { schedule_release(s, job) };' \
    cleanup.oil >"$d/cleanup.oil"
verify_program skipped-timeout-release "$d/main.oil" 'live after release 1'

sed '/let before = live_mask(table, h);/i\    if pass == 2 && id == 2 { expect(own_end(table, h.loan), 0) };' \
    cleanup.oil >"$d/cleanup.oil"
verify_program double-end-on-cancel "$d/main.oil" 'unexpected error 4'

sed 's/let outside = account(table, bad, before);/let outside = 0;/' cleanup.oil >"$d/cleanup.oil"
verify_program untracked-early-end "$d/main.oil" 'unexpected live mask 2'
if [[ -n $emulator ]]; then echo 'Both seeds produced identical images and maps for each target.'; fi
