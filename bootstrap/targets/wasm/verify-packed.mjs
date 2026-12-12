import assert from "node:assert/strict";

const runtime = ["--runtime"];
const size = 33554432;
const max = (1n << 64n) - 1n;

function main(body) {
  return `fn main()->unit needs{native}{${body}}`;
}

export function packedTests(compile, reject) {
  // Use a separate DataView and copyWithin for unaligned writes and overlaps.
  const app = main(`
    let word=packed_put_word(cell(0),cell(1));
    let saved=put_cell(5,word);
    let moved=packed_copy(cell(2),cell(3),cell(4));
    let amount=put_cell(6,moved);
  `);
  reject(app, /unproved workspace/);
  const api = compile(app, undefined, runtime).api;
  const cells = new BigUint64Array(api.memory.buffer, 131072);
  const bytes = new Uint8Array(api.memory.buffer, 131072, size);
  const expected = new Uint8Array(128);
  const words = new DataView(expected.buffer);
  for (let i = 0; i < expected.length; i++) expected[i] = i;
  bytes.set(expected, 128);
  for (const [dest, src, n] of [
    [1, 0, 100], [0, 1, 110], [59, 59, 64], [0, 112, 16], [113, 3, 15],
  ]) {
    const value = max - BigInt(src);
    cells.set([135n, value, BigInt(dest + 128), BigInt(src + 128), BigInt(n)]);
    words.setBigUint64(7, value, true);
    expected.copyWithin(dest, src, src + n);
    api.main();
    assert.equal(cells[5], value);
    assert.equal(cells[6], BigInt(n));
    assert.deepEqual(bytes.slice(128, 256), expected);
  }
  const end = BigInt(size);
  cells.set([end - 8n, 0x8877665544332211n, end, end, 0n]);
  api.main();
  assert.deepEqual([...bytes.slice(-8)], [17, 34, 51, 68, 85, 102, 119, 136]);
  assert.equal(cells[6], 0n);
  for (const offset of [end - 7n, 1n << 32n, max]) {
    cells[0] = offset;
    cells[1] = 0n;
    assert.throws(() => api.main(), WebAssembly.RuntimeError);
    assert.equal(cells.at(-1), 0x8877665544332211n);
  }
  for (const args of [
    [end - 1n, 128n, 2n], [128n, end - 1n, 2n], [end + 1n, 0n, 0n],
    [max, 128n, 2n], [128n, max, 2n], [128n, 0n, max],
  ]) {
    cells.set([96n, 0n, ...args]);
    assert.throws(() => api.main(), WebAssembly.RuntimeError);
    assert.equal(cells.at(-1), 0x8877665544332211n);
    assert.deepEqual(bytes.slice(128, 256), expected);
  }
  const fixed = compile(main(`
    let w=packed_put_word(33554424,18446744073709551615);
    let n=packed_copy(0,33554424,8);
    let echo=packed_set(n,42);
    let empty=packed_copy(33554432,33554432,0);
  `)).api;
  fixed.main();
  assert.deepEqual([...new BigUint64Array(fixed.memory.buffer, 131072, 2)], [max, 42n]);
  reject(main("let n=packed_copy(cell(0),0,1);"), /unproved packed span/);
  reject(main("let n=packed_copy(0,cell(0),1);"), /unproved packed span/);
  reject(main("let n=packed_copy(0,0,cell(0));"), /unproved packed span/);
  reject(main("let n=packed_copy(0,33554432,1);"), /unproved packed span/, runtime);
  reject(main("let w=packed_put_word(33554425,0);"), /unproved workspace/, runtime);
  reject("fn main()->unit{let n=packed_copy(0,0,1);}", /missing effect/);
  reject("fn main()->unit{let w=packed_put_word(0,1);}", /missing effect/);
  reject(main("let n=packed_copy(0,false,1);"), /argument type/);
}
