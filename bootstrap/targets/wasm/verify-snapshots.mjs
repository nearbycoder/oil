import assert from "node:assert/strict";

export function snapshotTests(compile, reject) {
  const runtime = ["--runtime"];
  const app = `
export fn size(data:bytes)->u64 { len(data) }
fn main()->unit needs{native}{
  let before=put_cell(2,bytes_remaining());
  let text=bytes_from_cells(cell(0),cell(1));
  let x=put_cell(8,33);
  let n=put_cell(3,size(text));
  let first=put_cell(4,byte_or(text,0,0));
  let last=put_cell(5,byte_or(text,sat_sub(n,1),0));
  let after=put_cell(6,bytes_remaining());
}`;
  reject(app, /requires --runtime/);
  reject(
    "fn main()->unit{let text=bytes_from_cells(0,0);}",
    /missing effect/,
    runtime,
  );
  reject(
    "fn main()->unit needs{native}{let text=bytes_from_cells(false,0);}",
    /argument type/,
    runtime,
  );
  reject(
    "fn main()->unit needs{native}{let text=bytes_remaining(1);}",
    /wrong argument count/,
    runtime,
  );
  const { api } = compile(app, undefined, runtime);
  const cells = new BigUint64Array(api.memory.buffer, 131072, 4194304);
  const base = 33685504n;
  const span = (n, at) => (BigInt(n) << 32n) | at;
  assert.equal(api.size(span(1, base)), 0n);
  cells.set([8n, 3n]);
  cells.set([79n, 105n, 108n], 8);
  api.main();
  assert.deepEqual([...cells.slice(2, 7)], [8388608n, 3n, 79n, 108n, 8388604n]);
  assert.equal(cells[8], 33n);
  assert.equal(api.size(span(3, base)), 3n);
  assert.equal(api.size(span(5, base)), 0n);
  assert.equal(api.size(span(3, base - 1n)), 0n);
  const bytes = new Uint8Array(api.memory.buffer, Number(base), 4);
  assert.deepEqual([...bytes], [79, 105, 108, 0]);
  api.main();
  assert.deepEqual([...bytes], [79, 105, 108, 0]);
  assert.equal(cells[4], 33n);
  for (const [at, n] of [
    [4194305n, 0n],
    [4194304n, 1n],
    [4194303n, 2n],
    [0n, 4194305n],
    [1n << 63n, 0n],
    [0n, 1n << 63n],
  ]) {
    cells.set([at, n]);
    assert.throws(() => api.main(), WebAssembly.RuntimeError);
  }
  cells.set([8n, 3n]);
  for (const byte of [0n, 256n, 1n << 63n]) {
    cells[9] = byte;
    assert.throws(() => api.main(), WebAssembly.RuntimeError);
  }
  cells.set([4194304n, 0n]);
  api.main();
  assert.equal(cells[2], 8388600n);
  assert.equal(cells[6], 8388599n);
  // Exhaust the arena exactly. A new instance starts with fresh capacity.
  const full = compile(app, undefined, runtime).api;
  const input = new BigUint64Array(full.memory.buffer, 131072, 4194304);
  input.set([100n, 2097151n]);
  input.fill(65n, 100);
  for (let i = 0; i < 4; i++) full.main();
  assert.equal(input[3], 2097151n);
  assert.equal(input[5], 65n);
  assert.equal(input[6], 0n);
  input[1] = 0n;
  assert.throws(() => full.main(), WebAssembly.RuntimeError);
  // Late pixel storage must not alias an earlier snapshot.
  const pixels = compile(
    `fn main()->unit needs{native}{
    let x=put_cell(0,65);
    let s=bytes_from_cells(0,1);
    let v=pixel_store(0,0);
    let check=put_cell(1,byte_or(s,0,0));
  }`,
    undefined,
    runtime,
  ).api;
  pixels.main();
  assert.equal(new BigUint64Array(pixels.memory.buffer, 131072, 2)[1], 65n);
}
