#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Linux x64 or ARM64 required' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
tools/opack/build.sh "$tmp/opack" "$host"
example=tools/ovis/example
"$tmp/opack" lock "$example" | cmp - "$example/Oil.lock"
"$tmp/opack" locked "$example" > "$tmp/tickets.oil"
for target in "$host" "$other"; do
    tools/ovis/build.sh "$tmp/$target" "$target"
    "seeds/oil-$host" build "$tmp/tickets.oil" -o "$tmp/tickets-$target" --target "$target"
    python3 -B tests/targets/check_elf.py "$target" "$tmp/$target" "$tmp/tickets-$target"
    if [[ -n $emulator ]]; then
        OIL_SEED="seeds/oil-$other" OIL_EMULATOR="$emulator" \
            tools/ovis/build.sh "$tmp/cross-$target" "$target"
        cmp "$tmp/$target" "$tmp/cross-$target"
    fi
    runner=()
    if [[ $target != "$host" ]]; then
        if [[ -z $emulator ]]; then
            echo "Skipped $target execution and comparison with its seed (no emulator configured)"
            continue
        fi
        runner=("$emulator")
    fi
    "${runner[@]}" "$tmp/$target" check "$example" > "$tmp/report-$target"
    "${runner[@]}" "$tmp/tickets-$target" | cmp - <(printf 'Day pass: 12\n')
done
python3 -B tools/ovis/verify.py "$tmp/opack" "$tmp/$host" "$emulator" "$tmp/$other" "seeds/oil-$host"
