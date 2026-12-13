// Check several files in the same instance, including bad loads between
// good ones. Only the direct API tests have a stdout import.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";

const [program, tests, ...cases] = process.argv.slice(2);
let output = "";
const unit = await WebAssembly.instantiate(readFileSync(tests), {
    oil: {emit_byte(byte) { output += String.fromCharCode(byte); }},
});
unit.instance.exports.main();
assert.equal(output, "end of transit tests\n");

const {instance, module} = await WebAssembly.instantiate(readFileSync(program));
assert.deepEqual(WebAssembly.Module.imports(module), []);
const {memory, main} = instance.exports;
const base = 131072;
const cells = new DataView(memory.buffer, base);
const cell = i => cells.getBigUint64(8 * i, true);
for (const name of cases) {
    const data = readFileSync(name + ".bin");
    new Uint8Array(memory.buffer, base, data.length).set(data);
    cells.setBigUint64(8 * 1500127, BigInt(data.length), true);
    main();
    const expected = readFileSync(name + ".txt", "ascii");
    if (expected.startsWith("err ")) {
        assert.equal(cell(1500126), BigInt(expected.slice(4)), name);
        assert.equal(cell(1500127), 0n, name);
    } else {
        const hashes = expected.trim() ? expected.trim().split("\n") : [];
        assert.equal(cell(1500126), 0n, name);
        assert.equal(cell(1500127), BigInt(hashes.length), name);
        for (const [tick, hash] of hashes.entries()) {
            assert.equal(cell(1631200 + tick), BigInt(hash), `${name} tick ${tick}`);
        }
    }
}
