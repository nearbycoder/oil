#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    "Linux x86_64") host=x64; other=arm64; runner=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=arm64; other=x64; runner=${QEMU_X86_64:-} ;;
    *) echo "Linux x64 or ARM64 required" >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
seed="./seeds/oil-linux-$host"
src=(tools/oawk/regex.oil tools/oawk/records.oil tools/oawk/main.oil)
"$seed" check "${src[@]}"
cat > "$d/record.expected" <<'EOF'
3|a:bc:def|a|bc|def
3|def->bc->def|def|bc|def
2|def->bc|def|bc
4|def->bc->->bc|def|bc||bc
1|ef->b|ef->b
0|
EOF
for cpu in "$host" "$other"; do
    "$seed" build tools/oawk/regex.oil tools/oawk/records.oil tools/oawk/test_records.oil -o "$d/edit-$cpu" --target "linux-$cpu"
    if [[ $cpu == "$host" ]]; then
        "$d/edit-$cpu" | cmp - "$d/record.expected"
    elif [[ -n $runner ]]; then
        "$runner" "$d/edit-$cpu" | cmp - "$d/record.expected"
    fi
    "$seed" build "${src[@]}" -o "$d/$cpu" --target "linux-$cpu"
    if readelf -l "$d/$cpu" | grep -Eq 'INTERP|DYNAMIC|RWE'; then
        echo "unexpected executable segment on $cpu" >&2
        exit 1
    fi
done
python3 tools/oawk/test.py "$d/$host"
if [[ -n $runner ]]; then
    "$runner" "./seeds/oil-linux-$other" build "${src[@]}" -o "$d/from-$other"
    cmp "$d/$other" "$d/from-$other"
    python3 tools/oawk/test.py "$runner" "$d/$other"
fi
