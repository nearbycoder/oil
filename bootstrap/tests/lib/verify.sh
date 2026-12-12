#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac

sha256sum -c SHA256SUMS
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
"./seeds/oil-$host" build oil.oil -o "$d/oil" --target "$host"
sources=(lib/ascii.oil lib/parse.oil lib/parse_u64.oil lib/hex.oil tests/lib/test.oil)
"$d/oil" check "${sources[@]}"
for target in linux-x64 linux-arm64; do
    "$d/oil" build "${sources[@]}" -o "$d/$target" --target "$target"
done

# Check exact output as well as the exit status of the native assertions.
printf 'deadbeef' >"$d/expected"
verify_library() {
    local target=$1
    shift
    if ! "$@" "$d/$target" >"$d/actual"; then
        cat "$d/actual" >&2
        return 1
    fi
    cmp "$d/expected" "$d/actual"
    echo "Verified Oil library on $target"
}
verify_library "$host"
if [[ $host == linux-x64 && -n ${QEMU_AARCH64:-} ]]; then
    verify_library linux-arm64 "$QEMU_AARCH64"
elif [[ $host == linux-arm64 && -n ${QEMU_X86_64:-} ]]; then
    verify_library linux-x64 "$QEMU_X86_64"
fi
