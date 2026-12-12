#!/usr/bin/env bash
# Optional integration fixture. Invoke using CRUDE_ROOT=/absolute/path ./verify.sh.
set -euo pipefail
tmp=$1 seed=$2 host=$3 emulator=$4 guest=$5
sources=("$CRUDE_ROOT"/src/{surface,text,png,ui,widgets,list,slider,button}.oil "$CRUDE_ROOT"/examples/button.oil)
cat >"$tmp/button-main.oil" <<'OIL'
fn main() -> unit needs { native } { button_scene_setup(); button_scene_paint() }
OIL
"$host" --runtime "${sources[@]}" "$tmp/button-main.oil" -o "$tmp/button.wasm"
if [[ -n $emulator ]]; then
    "$emulator" "$guest" --runtime "${sources[@]}" "$tmp/button-main.oil" -o "$tmp/guest.wasm"
    cmp "$tmp/button.wasm" "$tmp/guest.wasm"
fi

cat >"$tmp/button-native.oil" <<'OIL'
fn main() -> unit needs { native, stdout } {
    button_scene_setup();
    button_scene_paint();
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
