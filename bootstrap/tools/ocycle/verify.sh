#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
for target in "$host" "$other"; do
    "seeds/oil-$host" build oil.oil -o "$tmp/oil-$target" --target "$target"
    OIL_SEED="$tmp/oil-$host" tools/ocycle/build.sh "$tmp/$target" "$target"
    python3 -IB tests/targets/check_elf.py "$target" "$tmp/$target"
done
if [[ -n $emulator ]]; then
    export EMULATOR="$emulator" CROSS_OIL="$tmp/oil-$other"
    cat > "$tmp/cross" <<'RUN'
#!/usr/bin/env bash
exec "$EMULATOR" "$CROSS_OIL" "$@"
RUN
    chmod +x "$tmp/cross"
    for target in "$host" "$other"; do
        OIL_SEED="$tmp/cross" tools/ocycle/build.sh "$tmp/cross-$target" "$target"
        cmp "$tmp/$target" "$tmp/cross-$target"
    done
else
    echo "Skipping $other execution without QEMU" >&2
fi
python3 -IB tools/ocycle/verify.py "$tmp" "$host" "$other" "$emulator"
