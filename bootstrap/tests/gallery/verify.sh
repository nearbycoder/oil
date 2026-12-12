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
export TMPDIR="$tmp" GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL=''
cd "$tmp"
mkdir -p original/{src,examples,site,tools,tests,docs}
cp "$crude"/src/*.oil original/src/
cp "$crude"/examples/{*.oil,scenes.txt,highres.txt} original/examples/
cp "$crude"/site/{*.oil,*.mjs,*.html,*.css,*.svg,catalog.txt} original/site/
cp "$crude"/tools/{registry.oil,build-gallery.sh,oil-env.sh,oil-snapshot.sh,pages.py} original/tools/
cp "$crude"/tests/{*.replay,interactions.txt,pages.mjs} original/tests/
cp "$crude"/docs/hd-LICENSE.txt original/docs/
cp "$crude/oil.lock" original/
node "$repo/bootstrap/tests/gallery/edit.mjs"

echo "Crude reference Oil $(<original/oil.lock)"
OIL_HOME="$repo" original/tools/oil-snapshot.sh "$tmp/locked"

# Check the compiler source in this worktree, even between seed refreshes.
export OIL_HOME="$repo" OIL="$tmp/oil"
"$repo/bootstrap/seeds/oil-$host" build "$repo/bootstrap/oil.oil" -o "$OIL" --target "$host"
"$OIL" build original/tools/registry.oil -o "$tmp/registry"
targets=("$host")
if [[ -n $emulator ]]; then
    targets+=("$guest")
else
    echo "SKIP $guest execution (no emulator configured)"
fi
for target in "${targets[@]}"; do
    "$OIL" build "$repo"/bootstrap/targets/wasm/{source,binary,compile}.oil \
        -o "$tmp/$target-wasm" --target "$target"
done
for version in original edited; do
    echo "Building $version Crude galleries"
    (
        cd "$version"
        # Use Crude's own native and Pages pipelines for both references.
        export OIL_HOME="$tmp/locked" OIL="$tmp/locked/bootstrap/seeds/oil-$host"
        tools/build-gallery.sh "$PWD/reference" "$host"
        python3 -IB tools/pages.py "$PWD/pages"
    )
    for target in "${targets[@]}"; do
        "$version/tools/build-gallery.sh" "$tmp/$version/$target" "$target"
    done
done
node "$repo/bootstrap/tests/gallery/verify.mjs" "$host" "$guest" "$emulator"
