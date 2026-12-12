#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Verification requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
python3 -IB tools/oeffects/generate.py
for cpu in "$host" "$other"; do
    "seeds/oil-$host" build oil.oil -o "$tmp/oil-$cpu" --target "$cpu"
    OIL_SEED="$tmp/oil-$host" tools/oeffects/build.sh "$tmp/$cpu" "$cpu"
    python3 -IB tests/targets/check_elf.py "$cpu" "$tmp/$cpu"
done
if [[ -n $emulator ]]; then
    export EMULATOR="$emulator" CROSS_OIL="$tmp/oil-$other"
    cat > "$tmp/cross" <<'RUN'
#!/usr/bin/env bash
exec "$EMULATOR" "$CROSS_OIL" "$@"
RUN
    chmod +x "$tmp/cross"
    for cpu in "$host" "$other"; do
        OIL_SEED="$tmp/cross" tools/oeffects/build.sh "$tmp/cross-$cpu" "$cpu"
        cmp "$tmp/$cpu" "$tmp/cross-$cpu"
    done
fi
python3 -IB tools/oeffects/verify.py "$tmp" "$host" "$other" "$emulator"
