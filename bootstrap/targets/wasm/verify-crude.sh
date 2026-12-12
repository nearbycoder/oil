#!/usr/bin/env bash
# Optional integration fixture. Invoke using CRUDE_ROOT=/absolute/path ./verify.sh.
set -euo pipefail
tmp=$1 seed=$2 host=$3 emulator=$4 guest=$5

compile_wasm() {
    local output=$1
    shift
    "$host" "$@" -o "$output"
    if [[ -n $emulator ]]; then
        "$emulator" "$guest" "$@" | cmp "$output" -
    fi
}

sources=("$CRUDE_ROOT"/src/{surface,text,png,ui,widgets,list,slider,button}.oil "$CRUDE_ROOT"/examples/button.oil "$tmp/button-check.oil")
cat >"$tmp/button-check.oil" <<'OIL'
fn check_button_scene() -> unit needs { native } {
    button_scene_setup();
    let status = button_dispatch(err(18446744073709551615), true);
    let code = match status { ok(index) { 0 } err(e) { e } };
    ensure(code == 18446744073709551615, "lost button error");
    button_scene_paint()
}
OIL
cat >"$tmp/button-main.oil" <<'OIL'
fn main() -> unit needs { native } { check_button_scene() }
OIL
compile_wasm "$tmp/button.wasm" --runtime "${sources[@]}" "$tmp/button-main.oil"

cat >"$tmp/button-native.oil" <<'OIL'
fn main() -> unit needs { native, stdout } {
    check_button_scene();
    for i in range(182528) {
        let rgb = cell(i + 65536);
        let red = emit_byte(rgb / 65536);
        let green = emit_byte(rgb / 256);
        let blue = emit_byte(rgb);
    }
}
OIL
"$seed" build "${sources[@]}" "$tmp/button-native.oil" -o "$tmp/native-button"
"$tmp/native-button" > "$tmp/native.rgb"
node --input-type=module - "$tmp/button.wasm" "$tmp/native.rgb" <<'JS'
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
const {instance} = await WebAssembly.instantiate(readFileSync(process.argv[2]), {
  oil: {emit_byte(){assert.fail("Unexpected output during paint")}}
});
const {main,memory}=instance.exports;
main();
const cells=new BigUint64Array(memory.buffer,131072);
assert.equal(cells[0],496n);
assert.equal(cells[1],368n);
const rgb=Buffer.alloc(496*368*3);
for(let i=0;i<496*368;i++)rgb.writeUIntBE(Number(cells[i+65536]),3*i,3);
assert.deepEqual(rgb,readFileSync(process.argv[3]));
console.log("Verified Crude Button 496 × 368 RGB SHA256",createHash("sha256").update(rgb).digest("hex"));
JS

# Older Crude checkouts predate the high-resolution font. Its pure glyph
# table lets us check full-width FNV-1a hashes in both compiler modes.
font="$CRUDE_ROOT/src/hd_font.oil"
if [[ -f $font ]]; then
    cat >"$tmp/glyphs.oil" <<'OIL'
fn printable_hash(i: u64) -> result {
    if i > 94 { err(i) } else {
        let glyph = hd_table(i);
        let hash = fold j in range(len(glyph)) with h = 14695981039346656037 {
            wrap_mul(h ^ byte_or(glyph, j, 0), 1099511628211)
        };
        ok(hash)
    }
}
fn report(r: result) -> unit needs { stdout } {
    match r {
        ok(value) { write("ok "); print(value) }
        err(code) { write("err "); print(code) }
    }
}
fn main() -> unit needs { stdout } {
    for i in range(95) { report(printable_hash(i)) };
    report(printable_hash(18446744073709551615))
}
OIL
    "$seed" build "$font" "$tmp/glyphs.oil" -o "$tmp/native-glyphs"
    "$tmp/native-glyphs" > "$tmp/glyphs.txt"
    compile_wasm "$tmp/glyphs.wasm" "$font" "$tmp/glyphs.oil"
    compile_wasm "$tmp/glyphs-runtime.wasm" --runtime "$font" "$tmp/glyphs.oil"
    node --input-type=module - "$tmp/glyphs.txt" "$tmp/glyphs.wasm" "$tmp/glyphs-runtime.wasm" <<'JS'
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const expected = readFileSync(process.argv[2]);
const lines = expected.toString().trimEnd().split("\n");
assert.equal(lines.pop(), "err 18446744073709551615");
assert.equal(lines.length, 95);
for (const line of lines) assert.match(line, /^ok \d+$/);
assert(lines.some(line => BigInt(line.slice(3)) >= (1n << 63n)));
for (const path of process.argv.slice(3)) {
  const output = [];
  const { instance } = await WebAssembly.instantiate(readFileSync(path), {
    oil: { emit_byte(b) { output.push(b); } }
  });
  instance.exports.main();
  assert.deepEqual(Buffer.from(output), expected, path);
}
console.log("Verified full-width Crude glyph hashes and errors in both Wasm modes");
JS
fi
