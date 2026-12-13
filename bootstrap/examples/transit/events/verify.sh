#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd)
bootstrap=$(cd "$here/../../.." && pwd)
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    'Darwin arm64') host=macos-arm64 ;;
    *) echo 'Run on Linux x64/ARM64 or Apple silicon' >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
server=
cleanup() {
    # Wine may still be flushing the registry after the last PE exits.
    if [[ -n $server && -d $tmp/wine ]]; then "$server" -w; fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
seed=$bootstrap/seeds/oil-$host
sources=("$here/events.oil" "$here/fixture.oil")
native=("${sources[@]}" "$here/main.oil")
strict=(--must-use --strict-borrows)
oracle=(python3 -IB "$here/oracle.py" "$tmp/cases")

if [[ $host == macos-arm64 ]]; then
    (cd "$bootstrap" && shasum -a 256 -c SHA256SUMS)
else
    (cd "$bootstrap" && sha256sum -c SHA256SUMS)
fi
"${oracle[@]}"
"$seed" check --json --all "${strict[@]}" "${native[@]}"
if [[ $host == macos-arm64 ]]; then
    "$seed" build "${strict[@]}" "${native[@]}" -o "$tmp/$host"
    "${oracle[@]}" "$tmp/$host"
    exit
fi

for target in "$host" "$guest"; do
    args=(build "${strict[@]}" "${native[@]}" -o)
    "$seed" "${args[@]}" "$tmp/$target" --target "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "$bootstrap/seeds/oil-$guest" "${args[@]}" "$tmp/$target-cross" --target "$target"
        cmp "$tmp/$target" "$tmp/$target-cross"
    fi
done
"${oracle[@]}" "$tmp/$host"
if [[ -n $emulator ]]; then
    "${oracle[@]}" "$emulator" "$tmp/$guest"
else
    echo "$guest cross-built only (no emulator configured)"
fi

targets=$bootstrap/targets
"$targets/macos/rebuild.sh" "$tmp/macos"
cmp "$tmp/macos/oil-macos" "$bootstrap/seeds/oil-macos-arm64"
"$tmp/macos/oil-cross" check --json --all "${strict[@]}" "${native[@]}"
"$tmp/macos/oil-cross" build "${strict[@]}" "${native[@]}" -o "$tmp/macos-arm64"
echo 'macos-arm64 cross-built only'

"$seed" build "$targets/wasm"/{source,binary,compile}.oil -o "$tmp/oil-wasm"
for mode in standalone runtime; do
    flags=(--locations)
    if [[ $mode == runtime ]]; then flags+=(--runtime); fi
    "$tmp/oil-wasm" "${flags[@]}" "${sources[@]}" "$here/wasm.oil" -o "$tmp/$mode.wasm"
    node "$here/wasm.mjs" "$tmp/cases" "$tmp/$mode.wasm"
done

"$seed" build "$targets/windows"/{source,expressions,statements,pe,x64,main}.oil -o "$tmp/oil-pe"
"$tmp/oil-pe" check --json "${native[@]}"
"$tmp/oil-pe" build "${native[@]}" -o "$tmp/windows-x64.exe"
if [[ -n ${WINE:-} ]]; then
    server="$(dirname -- "$(command -v "$WINE")")/wineserver"
    if [[ ! -x $server ]]; then server=$(command -v wineserver); fi
    export WINEPREFIX="$tmp/wine" WINEDEBUG=-all WINEDLLOVERRIDES='winemenubuilder.exe,mscoree,mshtml='
    unset DISPLAY WAYLAND_DISPLAY
    "${oracle[@]}" "$WINE" "$tmp/windows-x64.exe"
else
    echo 'windows-x64 cross-built only (no WINE configured)'
fi
