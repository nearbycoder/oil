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
python3 -B test_receive.py
for example in hello args mirror stream packed-stream; do
    "$host_seed" build "$example.oil" -o "$tmp/$example"
done
"$host_seed" build counts.oil wc.oil -o "$tmp/wc"
sh verify-samples.sh "$tmp"

build sha sha256.oil sha_test.oil
build prepare prepare.oil
"$tmp/prepare-$host" ../../oil.oil "$tmp/before.oil" "$tmp/after.oil"
if [[ -n $emulator ]]; then
    "$emulator" "$tmp/prepare-$other" ../../oil.oil "$tmp/guest-before" "$tmp/guest-after"
    cmp "$tmp/before.oil" "$tmp/guest-before"
    cmp "$tmp/after.oil" "$tmp/guest-after"
fi
build shared "$tmp/before.oil" literals.oil "$tmp/after.oil" sha256.oil image.oil runtime.oil macho.oil
check() {
    local target=$1
    shift
    python3 -B verify_shared.py "$tmp" "$target" "$@"
}

if [[ -n $destination ]]; then mkdir "$tmp/suite"; fi
check "$host"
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
    mkdir "$destination"
    cp -R "$tmp/suite/." "$destination/"
    echo "Mac verification bundle written to $destination"
fi
