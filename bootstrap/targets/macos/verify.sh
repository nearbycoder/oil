#!/usr/bin/env bash
# Validation uses Python's independent SHA-256 and binary decoders.
set -euo pipefail
destination=
if (( $# )); then
    if [[ $# != 2 || $1 != --bundle || -z ${2:-} ]]; then
        echo "Usage: $0 [--bundle NEW_DIRECTORY]" >&2
        exit 2
    fi
    destination=$2
    if [[ $destination != /* ]]; then destination="$PWD/$destination"; fi
    if [[ -e $destination || -L $destination ]]; then
        echo "Refusing to overwrite $destination" >&2
        exit 2
    fi
fi
cd "$(dirname "$0")"
if [[ $(uname -sm) == 'Darwin arm64' ]]; then
    if [[ -n $destination ]]; then
        echo "Use ./rebuild.sh NEW_DIRECTORY on macOS" >&2
        exit 2
    fi
    exec ./verify-selfhost.sh
fi
case "$(uname -sm)" in
    "Linux x86_64") host=x64; other=arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=arm64; other=x64; emulator=${QEMU_X64:-} ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
host_seed=../../seeds/oil-linux-$host
guest_seed=../../seeds/oil-linux-$other

build() {
    local name=$1
    shift
    "$host_seed" build "$@" -o "$tmp/$name-$host"
    "$host_seed" build "$@" -o "$tmp/$name-$other" --target "linux-$other"
    if [[ -n $emulator ]]; then
        "$emulator" "$guest_seed" build "$@" -o "$tmp/$name-rebuilt"
        cmp "$tmp/$name-$other" "$tmp/$name-rebuilt"
    fi
}

# Exercise the sample assertions on the host before using them on Darwin.
sh -n verify-macos.sh
bash -n verify-ssh.sh
for example in hello args mirror stream packed-stream; do
    "$host_seed" build "$example.oil" -o "$tmp/$example"
done
"$host_seed" build counts.oil wc.oil -o "$tmp/wc"
sh verify-samples.sh "$tmp"

build sha sha256.oil sha_test.oil
build prepare prepare.oil
./rebuild.sh "$tmp/compiler"
cmp "$tmp/compiler/oil-macos" ../../seeds/oil-macos-arm64
cmp "$tmp/compiler/prepare" "$tmp/prepare-$host"
sources=()
while IFS= read -r source; do
    sources+=("$tmp/compiler/$source")
done <"$tmp/compiler/sources.txt"
build shared "${sources[@]}"
cmp "$tmp/compiler/oil-cross" "$tmp/shared-$host"
if [[ -n $emulator ]]; then
    "$emulator" "$tmp/prepare-$other" ../../oil.oil "$tmp/guest-before" "$tmp/guest-after"
    cmp "$tmp/compiler/src/before.oil" "$tmp/guest-before"
    cmp "$tmp/compiler/src/after.oil" "$tmp/guest-after"
    "$emulator" "$tmp/shared-$other" build "${sources[@]}" -o "$tmp/guest-macos"
    cmp "$tmp/compiler/oil-macos" "$tmp/guest-macos"
fi
python3 -B -c 'from verify import verify_image; import sys; verify_image(open(sys.argv[1], "rb").read())' "$tmp/compiler/oil-macos"
echo "Verified reproducible signed macOS compiler"
python3 -B verify_maps.py
../../tools/omac/verify.sh
check() {
    local target=$1
    shift
    python3 -B verify_shared.py "$tmp" "$target" "$@"
}

if [[ -n $destination ]]; then mkdir "$tmp/suite"; fi
check "$host"
if [[ $host == arm64 || -n $emulator ]]; then
    python3 -IB tests/faults/run.py "$tmp/shared-$host"
    python3 -IB ../../tests/darwin-spans/verify.py
fi
if [[ -n $emulator ]]; then
    check "$other" "$emulator"
else
    echo "SKIP linux-$other execution (no emulator configured)"
fi

if [[ -n $destination ]]; then
    for example in hello args mirror stream packed-stream; do
        "$tmp/shared-$host" "$example.oil" -o "$tmp/suite/$example"
    done
    cp verify-macos.sh verify-samples.sh native_suite.py "$tmp/suite/"
    cp ../../tools/owc/descriptor.py "$tmp/suite/"
    # Ship the complete shared source so native verification cannot
    # accidentally use the Linux preparation tool or its split outputs.
    boot="$tmp/suite/bootstrap"
    mac="$boot/targets/macos"
    mkdir -p "$boot/seeds" "$boot/tests/input" "$boot/tests/private-functions" "$mac"
    cp ../../oil.oil ../../SHA256SUMS "$boot/"
    cp "$tmp/compiler/oil-macos" "$boot/seeds/oil-macos-arm64"
    cp ../../seeds/oil-linux-{x64,arm64} "$boot/seeds/"
    cp -R ../../tests/{typed,generics,variants,parametric,loop-control} "$boot/tests/"
    cp ../../tests/input/{file.oil,verify.py} "$boot/tests/input/"
    cp ../../tests/private-functions/*.oil "$boot/tests/private-functions/"
    cp ./*.oil rebuild.sh verify-selfhost.sh verify-macos.sh verify.py verify_maps.py verify_private.py "$mac/"
    cp -R appkit "$mac/"
    mkdir -p "$boot/tools/oaddr"
    cp ../../tools/oaddr/{build.sh,*.oil} "$boot/tools/oaddr/"
    # Rebuild the standalone project driver from its shared sources on
    # the Mac, then exercise both locked examples with the native loader.
    mkdir -p "$boot/tools/"{omac,opack,odriver/templates} "$boot/examples" "$boot/lib"
    cp ../../tools/omac/{*.oil,*.py,*.sh,omac} "$boot/tools/omac/"
    cp -R ../../tools/omac/{peek,mac-app} "$boot/tools/omac/"
    cp ../../tools/opack/{manifest,order,imports,main}.oil "$boot/tools/opack/"
    cp ../../tools/odriver/{prepare.py,main.oil,compiler.oil,pack.oil,new.oil,launcher.oil} "$boot/tools/odriver/"
    cp ../../tools/odriver/templates/cli.oil "$boot/tools/odriver/templates/"
    cp ../../lib/ascii.oil "$boot/lib/"
    cp -R ../../examples/{project,tiles} "$boot/examples/"
    mkdir -p "$mac/tests" "$boot/lib/game/tests" "$boot/lib/raster"
    cp -R tests/io tests/game "$mac/tests/"
    cp ../../lib/game/*.oil "$boot/lib/game/"
    cp ../../lib/game/tests/oracle.py "$boot/lib/game/tests/"
    cp ../../lib/raster/*.oil "$boot/lib/raster/"
    python3 -IB tests/tools/verify.py --stage "$mac/tests/tools" "$host_seed" "$tmp/shared-$host"
    mkdir "$destination"
    cp -R "$tmp/suite/." "$destination/"
    echo "Mac verification bundle written to $destination"
fi
