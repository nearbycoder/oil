import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const [directory, file] = process.argv.slice(2);
const cases = JSON.parse(readFileSync(join(directory, "cases.json"), "utf8"));
const { instance } = await WebAssembly.instantiate(readFileSync(file));
const memory = Buffer.from(instance.exports.memory.buffer, 131072);
const limit = 1 << 20;
const mail = limit + 16;

function call(...args) {
    memory.fill(0xff, mail, mail + 88);
    args.forEach((n, i) => memory.writeBigUInt64LE(BigInt(n), mail + 8 * i));
    instance.exports.main();
    return [Number(memory.readBigUInt64LE(mail + 72)), Number(memory.readBigUInt64LE(mail + 80))];
}

for (const { name, path, seed, number, reason } of cases) {
    const data = readFileSync(join(directory, path));
    memory.fill(0xa5, 0, mail);
    if (seed !== null) {
        assert.deepEqual(call(1, seed, number), [0, data.length], name);
        assert.ok(data.equals(memory.subarray(0, data.length)), name);
        assert.equal(memory[data.length], 0xa5, name);
    } else {
        data.copy(memory);
    }
    const expected = reason ? [1, number * 256 + reason] : [0, number];
    assert.deepEqual(call(0, data.length), expected, name);
    assert.ok(data.equals(memory.subarray(0, data.length)), name);
}

// Reject full-width arguments before packing and leave the file intact.
assert.deepEqual(call(1, 42, 0), [0, 16]);
assert.deepEqual(call(2, 16, 1, 7, 1, 0, 31, 23, 0), [0, 1]);
const before = Buffer.from(memory.subarray(0, mail));
const max = (1n << 64n) - 1n;
assert.deepEqual(call(1, max, 10), [1, 5]);
assert.deepEqual(call(1, 42, max), [1, 6]);
for (const [index, value, reason] of [
    [0, max, 9], [1, 6, 10], [2, 257, 12], [3, 256, 13],
    [4, 65536, 13], [5, max, 13], [6, 65536, 11],
]) {
    const event = [2, 7, 1, 15, 0, 0, 0];
    event[index] = value;
    assert.deepEqual(call(2, 32, ...event), [1, reason]);
    assert.ok(before.equals(memory.subarray(0, mail)));
}

// Read an unaligned copy and the last slot at the last legal base.
const last = (1 << 25) - limit;
memory.copy(memory, limit + 257, 0, 32);
assert.deepEqual(call(3, limit + 257, 1), [0, 1]);
memory.writeUInt32LE(65535, last + limit - 16);
assert.deepEqual(call(3, last, 65535), [0, 65535]);
for (const [base, id] of [[last + 1, 65535], [0, 0], [0, 65536], [max, max]]) {
    assert.deepEqual(call(3, base, id), [0, 0]);
}
console.log(`${file} passed ${cases.length} replay cases and API checks`);
