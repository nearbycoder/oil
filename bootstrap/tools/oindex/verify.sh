#!/usr/bin/env bash
set -euo pipefail
lang2=0
if [[ ${1:-} == --lang2 ]]; then lang2=1; shift; fi
staged=${1:-}
if [[ -n $staged ]]; then staged=$(cd -- "$staged" && pwd); fi
cd -- "$(dirname -- "$0")/../.."
staged=${staged:-$PWD/seeds}
case "$(uname -sm)" in
  "Linux x86_64") host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
  "Linux aarch64") host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
  *) echo 'Requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
library=(tools/oindex/{scan,declarations,links,query,buffer,json}.oil)
planner=(tools/olint/builtins.oil tools/oindex/rename.oil)
sources=("${library[@]}" "${planner[@]}" tools/oindex/main.oil)
tools/oarray/build.sh "$tmp/oarray" "$host"
"$tmp/oarray" < tools/oarray/frame.oil > "$tmp/lowered.oil"
for target in "$host" "$other"; do
    ./seeds/oil-"$host" build "${sources[@]}" -o "$tmp/$target" --target "$target"
    python3 tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        "$emulator" ./seeds/oil-"$other" build "${sources[@]}" -o "$tmp/$target-cross" --target "$target"
        cmp "$tmp/$target" "$tmp/$target-cross"
    fi
    runner=()
    if [[ $target != "$host" ]]; then
        if [[ -z $emulator ]]; then continue; fi
        runner=("$emulator")
    fi
    ./seeds/oil-"$host" build "${library[@]}" tools/oagent/context.oil -o "$tmp/context-$target" --target "$target"
    ./seeds/oil-"$host" build "${library[@]}" "${planner[@]}" tools/oagent/rewrite.oil -o "$tmp/rewrite-$target" --target "$target"
    python3 tools/oindex/tests/wildcards.py "$tmp/$target" "$tmp/context-$target" "$tmp/rewrite-$target" \
        "./seeds/oil-$target" "${runner[@]}"
    python3 tools/oindex/tests/option_fields.py "$tmp/$target" "$tmp/context-$target" "$tmp/rewrite-$target" \
        "./seeds/oil-$target" "${runner[@]}"
    tools/osession/build.sh "$tmp/session-$target" "$target"
    python3 -IB tools/oindex/tests/readings.py "$tmp/$target" "$tmp/session-$target" \
        "$tmp/context-$target" "$tmp/rewrite-$target" "$staged/oil-$target" "$target" "${runner[@]}"
    route_compiler=
    if (( lang2 )); then route_compiler="$staged/oil-$target"; fi
    python3 -IB tools/oindex/tests/record_arrays.py "$tmp/$target" "$tmp/session-$target" "$tmp/rewrite-$target" \
        "$route_compiler" "${runner[@]}"
    python3 -IB tools/oindex/tests/native_arrays.py "$tmp/$target" "$tmp/session-$target" "$tmp/rewrite-$target" \
        "./seeds/oil-$target" "$tmp/lowered.oil" "$staged/oil-$target" "${runner[@]}"
    python3 -IB tools/oindex/tests/option_arrays.py "$tmp/$target" "$tmp/session-$target" "$tmp/rewrite-$target" \
        "$tmp/oarray" "./seeds/oil-$target" "$staged/oil-$target" "${runner[@]}"
    ./seeds/oil-"$host" build oil.oil -o "$tmp/oil-$target" --target "$target"
    python3 -IB tools/oindex/tests/private_functions.py "$tmp/$target" "$tmp/context-$target" "$tmp/rewrite-$target" \
        "$tmp/oil-$target" "${runner[@]}"
done
python3 tools/oindex/verify.py "$tmp/$host"
if [[ -n $emulator ]]; then
    python3 tools/oindex/verify.py "$emulator" "$tmp/$other"
else
    echo "Skipped execution on $other and second-seed comparison (no emulator configured)"
fi
python3 tools/oindex/rename.py "$tmp/$host" "./seeds/oil-$host" "$emulator" "$tmp/$other" "./seeds/oil-$other"
python3 tools/oindex/corpus.py "./seeds/oil-$host" "$tmp/$host" "$emulator" "$tmp/$other" "${sources[@]}"
