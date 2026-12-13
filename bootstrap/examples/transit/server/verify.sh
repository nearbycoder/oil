#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../../../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Run on Linux x64 or ARM64' >&2; exit 2 ;;
esac
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
t=bootstrap/examples/transit
(cd bootstrap && sha256sum -c SHA256SUMS)
(cd "$t/events" && sha256sum -c SHA256SUMS)
sources=(bootstrap/lib/tasks/tasks.oil bootstrap/lib/reactor/{timers,reader,writer}.oil
         "$t"/{events/events,core/sim,core/replay,server/storage,server/main}.oil)
flags=(--must-use --strict-borrows)
compile() {
    local suffix=$1
    shift
    echo "$* check --json --all ${flags[*]}"
    timeout 60 "$@" check --json --all "${flags[@]}" "${sources[@]}"
    for target in "$host" "$guest"; do
        echo "$* build ${flags[*]} SOURCES -o NEW --target $target"
        timeout 60 "$@" build "${flags[@]}" "${sources[@]}" -o "$work/$target$suffix" --target "$target"
    done
}
compile "" "bootstrap/seeds/oil-$host"
if [[ -n $emulator ]]; then
    compile "-other" "$emulator" "bootstrap/seeds/oil-$guest"
    for target in "$host" "$guest"; do cmp "$work/$target" "$work/$target-other"; done
fi
timeout 90 python3 -IB "$t/server/test.py" "$host" "$work/$host"
if [[ -n $emulator ]]; then
    timeout 90 python3 -IB "$t/server/test.py" "$guest" "$emulator" "$work/$guest"
else
    echo "$guest cross-built only. Set the matching QEMU variable to execute it."
fi
