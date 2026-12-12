#!/usr/bin/env bash
# Optional integration test. Run all Crude build tools in a private copy.
set -euo pipefail
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Need a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
if [[ $emulator == */* ]]; then emulator=$(realpath -e -- "$emulator"); fi
repo=$(cd -- "$(dirname -- "$0")/../../.." && pwd -P)
crude=$(realpath -e -- "${CRUDE_ROOT:?Set CRUDE_ROOT to a trusted Crude checkout}")
scratch=$(realpath -e -- "${TMPDIR:-/tmp}")
if [[ $scratch/ == "$crude/"* ]]; then
    echo "Choose a TMPDIR outside Crude" >&2
    exit 1
fi
tmp=$(mktemp -d "$scratch/oil-gallery.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
export TMPDIR="$tmp"
cd "$tmp"
mkdir src examples site tools
cp "$crude"/src/*.oil src/
cp "$crude"/examples/{*.oil,scenes.txt} examples/
cp "$crude"/site/{host.oil,runtime.mjs} site/
cp "$crude"/tools/{registry.oil,build-gallery.sh,oil-env.sh,oil-snapshot.sh} tools/
cp "$crude/oil.lock" .

# Use Crude's locked native compiler and libraries as an independent reference.
echo "Crude reference Oil $(<oil.lock)"
GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL='' OIL_HOME="$repo" tools/oil-snapshot.sh "$tmp/locked"
OIL_HOME="$tmp/locked" OIL="$tmp/locked/bootstrap/seeds/oil-$host" \
    tools/build-gallery.sh "$tmp/reference" "$host"

# Check the compiler source in this worktree, even between seed refreshes.
export OIL_HOME="$repo" OIL="$tmp/oil"
"$repo/bootstrap/seeds/oil-$host" build "$repo/bootstrap/oil.oil" -o "$OIL" --target "$host"
"$OIL" build tools/registry.oil -o "$tmp/registry"
targets=("$host")
if [[ -n $emulator ]]; then
    targets+=("$guest")
else
    echo "SKIP $guest execution (no emulator configured)"
fi
for target in "${targets[@]}"; do
    tools/build-gallery.sh "$tmp/$target" "$target"
    "$OIL" build "$repo"/bootstrap/targets/wasm/{source,binary,compile}.oil \
        -o "$tmp/$target-wasm" --target "$target"
done
node "$repo/bootstrap/tests/gallery/verify.mjs" "$host" "$guest" "$emulator"
