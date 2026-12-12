#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Need a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
(cd ../.. && sha256sum -c SHA256SUMS)
seed=../../seeds/oil-$host
"$seed" check --json --all --must-use --strict-borrows ../../lib/streams/bulk.oil options.oil stream.oil headers.oil main.oil
# Model a missing procfs and fragmented reverse reads without needing
# privileges, a different filesystem or runtime changes.
sed -e 's|/proc/self/fd/0|/dev/null/no-fd|' -e 's/packed_read(/partial_read(/g' stream.oil > "$tmp/stream.oil"
for target in "$host" "$other"; do
    ./build.sh "$tmp/$target" "$target"
    python3 ../../tests/targets/check_elf.py "$target" "$tmp/$target"
    "$seed" build --must-use --strict-borrows ../../lib/streams/bulk.oil options.oil "$tmp/stream.oil" tests/probe.oil \
        -o "$tmp/$target-probe" --target "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "../../seeds/oil-$other" build ../../lib/streams/bulk.oil options.oil stream.oil headers.oil main.oil \
            -o "$tmp/$target-other" --target "$target"
        cmp "$tmp/$target" "$tmp/$target-other"
    fi
done
python3 verify.py "$tmp/$host"
python3 tests/probe.py "$tmp/$host-probe"
if [[ -n $emulator ]]; then
    python3 verify.py "$emulator" "$tmp/$other"
    python3 tests/probe.py "$emulator" "$tmp/$other-probe"
else
    echo "Skipped $other execution and second-seed comparison (no emulator configured)"
fi
