#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
seeds=${1:-"$here/../../seeds"}
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
if [[ $# == 0 ]]; then (cd "$here/../.." && sha256sum -c SHA256SUMS); fi
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
flags=(--must-use --strict-borrows)
libs=("$here/../../lib/wire/wire.oil" "$here/../../lib/frames/frames.oil")
sources=("${libs[@]}" "$here/main.oil")

# This call would overwrite movements that have yet to be decoded.
cat > "$tmp/alias.oil" <<'OIL'
fn main() -> unit needs { native } {
    let data = packed_slice(0, 17);
    match expand(data, data) { ok(size) { } err(problem) { } }
}
OIL

build_images() {
    local suffix=$1 status=0 target
    shift
    "$@" check "${flags[@]}" "${sources[@]}"
    "$@" check "${flags[@]}" "${libs[@]}" "$here/sensor.oil" "$tmp/alias.oil" \
        2>"$tmp/reject" || status=$?
    if [[ $status != 2 ]] || ! grep -Fq 'cannot pass borrowed source to mutable parameter' "$tmp/reject"; then
        echo 'Expected rejection of aliased sensor buffers' >&2
        cat "$tmp/reject" >&2
        exit 1
    fi
    for target in "$host" "$guest"; do
        "$@" build "${flags[@]}" "${sources[@]}" -o "$tmp/$target$suffix" --target "$target"
    done
}

build_images '' "$seeds/oil-$host"
python3 -IB "$here/oracle.py" "$tmp/$host"
echo "Verified framed sensor on $host"
if [[ -n $emulator ]]; then
    build_images .cross "$emulator" "$seeds/oil-$guest"
    for target in "$host" "$guest"; do cmp "$tmp/$target" "$tmp/$target.cross"; done
    echo 'Both seeds emitted identical images per target.'
    python3 -IB "$here/oracle.py" "$emulator" "$tmp/$guest"
    echo "Verified framed sensor on $guest"
else
    echo "Built $guest. Set the guest emulator path to run it and compare seeds."
fi
