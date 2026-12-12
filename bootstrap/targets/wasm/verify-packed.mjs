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
  searchTests(compile, reject);
  aggregateTests(compile, reject);
}

function searchTests(compile, reject) {
  const ops = ["packed_find", "packed_find2", "packed_find_special", "packed_find_pair"];
  const source = main(ops.map((op, j) =>
    `if cell(3)==${j} {let result=put_cell(4,${op}(cell(0),cell(1),cell(2)));}`
  ).join(";"));
  const api = compile(source, undefined, runtime).api;
  const args = new BigUint64Array(api.memory.buffer, 131072, 5);
  const data = new Uint8Array(api.memory.buffer, 131072, size);
  const base = size - 136;
  const tail = data.subarray(base);
  for (let i = 0; i < tail.length; i++) tail[i] = [32, 65, 127, 128, 0, 255, 31, 10][i % 8];
  for (const [kind, op] of ops.entries()) {
    const limit = kind === 0 ? 255 : 65535;
    const adjacent = kind === 3;
    for (const pair of [0, 65, 99, 0xff00, 0x807f, 0xffff]) {
      const pattern = pair & limit;
      const lo = pattern & 255, hi = pattern >> 8;
      for (let n = 0; n <= 132; n++) {
        const start = size - n - Number(adjacent && n > 0);
        const hit = data.subarray(start, start + n).findIndex((x, i) => {
          if (adjacent) return x === lo && data[start + i + 1] === hi;
          return x === lo || (kind > 0 && x === hi) || (kind === 2 && (x < 32 || x >= 128));
        });
        args.set([BigInt(start), BigInt(n), BigInt(pattern), BigInt(kind)]);
        api.main();
        assert.equal(args[4], BigInt(start + (hit < 0 ? n : hit)), op);
      }
    }
    for (const [start, count, pattern] of [
      [max, 0n, 0n], [1n, max, 0n], [BigInt(size - 1), 2n, 0n],
      [0n, 0n, BigInt(limit + 1)], [0n, 1n, max],
      ...(adjacent ? [[BigInt(size - 1), 1n, 0n]] : []),
    ]) {
      args.set([start, count, pattern, BigInt(kind), max]);
      assert.throws(() => api.main(), WebAssembly.RuntimeError);
      assert.equal(args[4], max);
    }
    reject(main(`let i=${op}(0,cell(0),0);`), /unproved packed span/);
    reject(main(`let i=${op}(0,1,cell(0));`), /unproved packed pattern/);
    reject(main(`let i=${op}(0,1,${limit + 1});`), /unproved packed pattern/, runtime);
    reject(`fn main()->unit{let i=${op}(0,0,0);}`, /missing effect/);
  }
  reject(main("let i=packed_find_pair(33554431,1,0);"), /unproved packed span/, runtime);
  const proof = compile(main(`
    let a=packed_set(9,13);
    let b=packed_set(10,10);
    let c=packed_set(packed_find_pair(4,8,2573),50);
    let d=packed_set(13,packed_find(5,10,50)-5);
    let none=packed_find_pair(33554432,0,0);
  `)).api;
  proof.main();
  assert.equal(new Uint8Array(proof.memory.buffer, 131072)[13], 4);
}

function aggregateTests(compile, reject) {
  const api = compile(main(`
    let start=cell(0);
    let count=cell(1);
    let pattern=cell(2);
    if cell(3)==0 {
      let a=put_cell(4,packed_count(start,count,pattern));
      let b=put_cell(5,packed_mask(start,count,pattern));
    } else {
      let c=put_cell(5,packed_pair_mask(start,count,pattern));
    }
  `), undefined, runtime).api;
  const args = new BigUint64Array(api.memory.buffer, 131072, 6);
  const data = new Uint8Array(api.memory.buffer, 131072, size);
  for (let i = size - 65; i < size; i++) data[i] = i % 5 < 2 ? 0xff : 0;
  for (let n = 0; n <= 64; n++) {
    for (const pair of [false, true]) {
      const start = size - n - Number(pair && n > 0);
      for (const pattern of pair ? [0, 0xff, 0xff00, 0xffff] : [0, 255]) {
        let count = 0n, mask = 0n;
        for (let i = 0; i < n; i++) {
          const x = data[start + i] + (pair ? 256 * data[start + i + 1] : 0);
          if (x === pattern) {
            count++;
            mask |= 1n << BigInt(i);
          }
        }
        args.set([BigInt(start), BigInt(n), BigInt(pattern), BigInt(pair)]);
        api.main();
        if (!pair) assert.equal(args[4], count);
        assert.equal(args[5], mask);
      }
    }
  }
  for (const pair of [0n, 1n]) {
    args.set([128n, 64n, 0n, pair]);
    api.main();
    assert.equal(args[5], max);
    for (const [start, n, pattern] of [
      [128n, 65n, 0n], [128n, max, 0n], [max, 1n, 0n],
      [128n, 0n, pair ? 65536n : 256n], [BigInt(size) - pair, 1n, 0n],
    ]) {
      args.set([start, n, pattern, pair]);
      assert.throws(() => api.main(), WebAssembly.RuntimeError);
    }
  }
  const full = compile(main(`
    let n=packed_count(0,33554432,0);
    let out=put_cell(0,n);
    let b=packed_set(8,packed_mask(64,8,0));
    let c=packed_set(9,packed_pair_mask(64,7,0));
    let d=packed_set(10,packed_count(64,129,0));
  `)).api;
  full.main();
  assert.deepEqual([...new BigUint64Array(full.memory.buffer, 131072, 2)], [33554432n, 0x817fffn]);
  for (const op of ["packed_mask", "packed_pair_mask"]) {
    reject(main(`let m=${op}(0,cell(1),0);`), /unproved packed mask width/);
    reject(main(`let m=${op}(0,65,0);`), /unproved packed mask width/, runtime);
    reject(main(`let m=packed_set(0,${op}(0,9,0));`), /unproved byte value/);
    reject(`fn main()->unit{let m=${op}(0,0,0);}`, /missing effect/);
  }
  reject(main("let c=packed_count(1,33554432,0);"), /unproved packed span/);
  reject(main("let c=packed_count(0,1,256);"), /unproved packed pattern/);
  reject("fn main()->unit{let c=packed_count(0,1,0);}", /missing effect/);
}
