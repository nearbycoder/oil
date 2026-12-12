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
# Use the same source and seed snapshots for both builds even during
# active development. An edited input between runs is not a compiler mismatch.
cp tools/oawk/{number,regex,records,engine,main,test_records}.oil "$d/"
cp tools/oawk/test.py "$d/cli.py"
cp tools/oawk/engine/test.py "$d/engine.py"
cp "seeds/oil-linux-$host" "$d/"
if [[ -n $runner ]]; then cp "seeds/oil-linux-$other" "$d/"; fi
seed="$d/oil-linux-$host"
flags=(--must-use --strict-borrows)
src=("$d"/{number,regex,records,engine,main}.oil)
"$seed" check "${flags[@]}" "${src[@]}"
cat > "$d/record.expected" <<'EOF'
3|a:bc:def|a|bc|def
5|a:bc:def|a|bc|def||
3|def->bc->def|def|bc|def
2|def->bc|def|bc
4|def->bc->->bc|def|bc||bc
1|ef->b|ef->b
0|
2|a:bc:def->|a:bc:def|
EOF
for cpu in "$host" "$other"; do
    "$seed" build "${flags[@]}" "$d"/{regex,records,test_records}.oil -o "$d/edit-$cpu" --target "linux-$cpu"
    if [[ $cpu == "$host" ]]; then
        "$d/edit-$cpu" | cmp - "$d/record.expected"
    elif [[ -n $runner ]]; then
        "$runner" "$d/edit-$cpu" | cmp - "$d/record.expected"
    fi
    "$seed" build "${flags[@]}" "${src[@]}" -o "$d/$cpu" --target "linux-$cpu"
    if readelf -l "$d/$cpu" | grep -Eq 'INTERP|DYNAMIC|RWE'; then
        echo "unexpected executable segment on $cpu" >&2
        exit 1
    fi
done
python3 "$d/cli.py" "$d/$host"
python3 "$d/engine.py" "$d/$host"
if [[ -n $runner ]]; then
    "$runner" "$d/oil-linux-$other" build "${flags[@]}" "${src[@]}" -o "$d/from-$other"
    cmp "$d/$other" "$d/from-$other"
    python3 "$d/cli.py" "$runner" "$d/$other"
    python3 "$d/engine.py" "$runner" "$d/$other"
fi

tools/oawk/number/verify.sh
tools/oawk/regex/verify.sh
