#!/usr/bin/env bash
# Test-only tools. The generator itself is a freestanding Oil binary.
set -euo pipefail
seeds=$(cd -- "${1:-$(dirname -- "$0")/../../seeds}" && pwd)
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Need a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
seed=$seeds/oil-$host
sources=(source.oil binary.oil compile.oil)
"$seed" check --must-use --strict-borrows "${sources[@]}"
if [[ -n $emulator ]]; then
    "$emulator" "$seeds/oil-$guest" check --must-use --strict-borrows "${sources[@]}"
fi
for target in "$host" "$guest"; do
    "$seed" build --must-use --strict-borrows "${sources[@]}" -o "$tmp/$target" --target "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "$seeds/oil-$guest" build --must-use --strict-borrows "${sources[@]}" \
            -o "$tmp/$target-from-guest" --target "$target"
        cmp "$tmp/$target" "$tmp/$target-from-guest"
    fi
done

# Use the current checker for features newer than the checked-in seeds.
"$seed" build ../../oil.oil -o "$tmp/native-oil"
"$tmp/native-oil" build ../../tests/private-functions/main.oil -o "$tmp/native-private"
"$tmp/native-private" > "$tmp/private"
python3 -IB prepare-order.py "$tmp" "$tmp/native-oil" "$host" > "$tmp/order.json"
OIL_SEED="$seed" ../../tools/oarray/build.sh "$tmp/oarray" "$host"
python3 -IB prepare-arrays.py "$tmp" "$tmp/native-oil" "$host" "$seed" > "$tmp/arrays.json"
"$seed" build output.oil -o "$tmp/native-output"
"$tmp/native-output" > "$tmp/stdout"
"$seed" build ../../slices.oil -o "$tmp/native-slices"
"$tmp/native-slices" > "$tmp/slices"
"$seed" build event.oil -o "$tmp/native-event"
"$tmp/native-event" > "$tmp/event"
"$seed" build ../../tests/ranges/timing.oil -o "$tmp/native-timing"
"$tmp/native-timing" > "$tmp/timing"
python3 -IB prepare-const.py "$tmp" "$seed" "$host" > "$tmp/constants.json"
python3 -IB prepare-folding.py "$tmp" > "$tmp/folding.json"
python3 -IB prepare-record-options.py "$tmp" "$seed" > "$tmp/record-options.json"
python3 -IB prepare-generics.py "$tmp" "$tmp/native-oil" > "$tmp/generics.json"
python3 -IB prepare-enums.py "$tmp" "$tmp/native-oil" > "$tmp/enums.json"
python3 -IB prepare-iteration.py "$tmp" "$tmp/native-oil" > "$tmp/iteration.json"
python3 -IB prepare-interpolation.py "$tmp" "$tmp/native-oil" > "$tmp/interpolation.json"
python3 -IB prepare-wildcards.py "$tmp" "$seed" "$host" > "$tmp/wildcards.json"
python3 -IB prepare-signed.py "$tmp" "$seed" "$host" > "$tmp/signed.json"
node ../../examples/wasm-compiler/prepare.mjs > "$tmp/compiler.oil"
"$seed" build ../../tests/try/bindings.oil -o "$tmp/native-try"
"$tmp/native-try" > "$tmp/try"
"$seed" build ../../tests/portable/typed.oil -o "$tmp/native-typed"
"$tmp/native-typed" > "$tmp/typed"
"$seed" build loop-control.oil -o "$tmp/native-loops"
"$tmp/native-loops" > "$tmp/loops"
for name in order nested ranges loops; do
    "$seed" build "../../tests/match-guards/pass/$name.oil" -o "$tmp/native-guard-$name"
    "$tmp/native-guard-$name" > "$tmp/guard-$name"
done

# Run the very same example as a native Oil program as well as via Wasm.
cat > "$tmp/driver.oil" <<'OIL'
fn main() -> unit needs { stdout } {
    print(tick(1023, 2));
    print(average(100, 0));
    print(average(18446744073709551615, 3));
    print(if admit(2, 3) { 1 } else { 0 });
    print(offset(1023, 1023));
    print(mix(18446744073709551615, 1));
    print(fingerprint(42));
    print(balance(18446744073709551614, 5, 1));
    print(balance(5, 0, 6))
}
OIL
"$seed" build example.oil "$tmp/driver.oil" -o "$tmp/native"
"$tmp/native" > "$tmp/expected"
cat > "$tmp/lib-driver.oil" <<'OIL'
fn tagged(status: result) -> u64 {
    match status {
        ok(v) { wrap_mul(v, 2) }
        err(code) { wrap_add(wrap_mul(code, 2), 1) }
    }
}
fn main() -> unit needs { stdout } {
    print(if ascii_is_digit(53) { 1 } else { 0 });
    print(ascii_hex_value(66));
    print(if ascii_equal_ignore_case("Oil", "oIL") { 1 } else { 0 });
    print(tagged(parse_decimal("9223372036854775807")));
    print(tagged(parse_hex("8000000000000000")));
    print(hex_byte(18446744073709551615, 15))
}
OIL
"$seed" build ../../lib/{ascii,parse,hex}.oil "$tmp/lib-driver.oil" -o "$tmp/native-lib"
"$tmp/native-lib" > "$tmp/expected-lib"
cat > "$tmp/game-driver.oil" <<'OIL'
fn main() -> unit needs { native, stdout } {
    for i in range(240) {
        save(0, if i<60 {0} else { if i<120 {1} else {if i<180 {2} else {0}} });
        step();
        for k in range(8) { print(cell(k + 1)) }
    }
}
OIL
"$seed" build drip.oil "$tmp/game-driver.oil" -o "$tmp/native-game"
"$tmp/native-game" > "$tmp/game"
cat > "$tmp/view-driver.oil" <<'OIL'
fn main() -> unit needs { native, stdout } {
    for i in range(48) {
        save(0, if i < 35 { 0 } else { 2 });
        step();
        if i == 0 || i == 32 || i == 47 {
            paint();
            for j in range(12288) {
                let rgba = pixel_load(j);
                let red = emit_byte(rgba);
                let green = emit_byte(rgba / 256);
                let blue = emit_byte(rgba / 65536);
                let alpha = emit_byte(rgba / 16777216);
            }
        }
    }
}
OIL
"$seed" build drip.oil drip-view.oil "$tmp/view-driver.oil" -o "$tmp/native-view"
"$tmp/native-view" > "$tmp/pixels"
"$tmp/$host" drip.oil drip-view.oil drip-main.oil -o "$tmp/drip.wasm"
"$seed" build drip-page.oil -o "$tmp/pack"
"$tmp/pack" "$tmp/drip.wasm" drip.template.html "$tmp/drip.html"
if [[ -n $emulator ]]; then
    "$seed" build drip-page.oil -o "$tmp/pack-guest" --target "$guest"
    "$emulator" "$tmp/pack-guest" "$tmp/drip.wasm" drip.template.html "$tmp/guest.html"
    cmp "$tmp/drip.html" "$tmp/guest.html"
fi
args=("$tmp" "$tmp/$host")
if [[ -n $emulator ]]; then
    args+=("$emulator" "$tmp/$guest")
else
    echo "Skipping $guest execution because no emulator was supplied"
fi
node verify.mjs "${args[@]}"
node verify-capacity.mjs "${args[@]}"

if [[ ${CRUDE_GALLERY:-0} == 1 ]]; then
    export CRUDE_ROOT=${CRUDE_ROOT:-../../../../crude}
    node verify-gallery.mjs "$CRUDE_ROOT" "$seed" "${args[@]}"
fi
if [[ -n ${CRUDE_ROOT:-} ]]; then
    ./verify-crude.sh "$tmp" "$seed" "$tmp/$host" "$emulator" "$tmp/$guest"
fi
