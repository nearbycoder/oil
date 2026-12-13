import assert from "node:assert/strict";

function signedCells(compile, reject) {
  const main = expr => `fn main()->unit needs{native}{let n=${expr};}`;
  for (const args of [[], ["--runtime"]]) {
    const { api } = compile(main("put_cell_i64(4194303,cell_i64(0))"), undefined, args);
    const view = new DataView(api.memory.buffer, 131072);
    for (const value of [-(1n << 63n), -1n, 0n, (1n << 63n) - 1n]) {
      view.setBigInt64(0, value, true);
      api.main();
      assert.equal(view.getBigInt64(4194303 * 8, true), value);
    }
    for (const expr of ["cell_i64(0)", "put_cell_i64(0,-1)"]) {
      reject(main(expr).replace(" needs{native}", ""), /missing effect/, args);
    }
    for (const expr of ["cell_i64()", "cell_i64(0,1)", "put_cell_i64(0)", "put_cell_i64(0,-1,2)"]) {
      reject(main(expr), /wrong argument count/, args);
    }
    for (const expr of ["cell_i64(4194304)", "put_cell_i64(18446744073709551615,-1)"]) {
      reject(main(expr), /unproved workspace index/, args);
    }
    const loan = i => `fn main()->unit needs{native}{
      for x in slice(packed_slice(7,2)){let n=put_cell_i64(${i},cell_i64(1));}
    }`;
    reject(loan(0), /write overlaps borrowed slice/, args);
    reject(loan(1), /write overlaps borrowed slice/, args);
    compile(loan(2), undefined, args).api.main();
  }
  // Runtime guards must check the full u64 before conversion to an i32 address.
  for (const expr of ["cell_i64(cell(0))", "put_cell_i64(cell(0),-2)"]) {
    reject(main(expr), /unproved workspace index/);
    const { api } = compile(main(expr), undefined, ["--runtime"]);
    const view = new DataView(api.memory.buffer, 131072);
    for (const index of [4194304n, 1n << 32n, (1n << 64n) - 1n]) {
      view.setBigUint64(0, index, true);
      assert.throws(() => api.main(), WebAssembly.RuntimeError);
      assert.equal(view.getBigUint64(0, true), index);
    }
    view.setBigUint64(0, 4194303n, true);
    api.main();
    assert.equal(view.getBigInt64(4194303 * 8, true), expr.startsWith("put") ? -2n : 0n);
  }
}

export function memoryTests(compile, reject) {
  signedCells(compile, reject);
  const pure = compile("export fn n()->u64{pixel_capacity()}").api;
  assert.equal(pure.memory, undefined);
  assert.equal(pure.n(), 16777216n);
  const surface = compile(`
fn main()->unit needs{native}{
  let a=pixel_store(0,4294967295);
  let b=put_cell(4194303,a);
  let c=pixel_store(pixel_capacity()-1,pixel_load(0));
  let d=pixel_store(1,305419896);
  let e=put_cell(0,pixel_load(pixel_capacity()-1));
}
  `).api;
  assert.equal(surface.memory.buffer.byteLength, 1538 * 65536);
  const pixels = new DataView(surface.memory.buffer, 33685504);
  assert.equal(pixels.getUint32(0, true), 0);
  surface.main();
  assert.equal(pixels.getUint32(0, true), 4294967295);
  assert.equal(pixels.getUint32(4, true), 305419896);
  assert.equal(pixels.getUint32(4 * 16777215, true), 4294967295);
  const cells = new DataView(surface.memory.buffer, 131072);
  assert.equal(cells.getBigUint64(0, true), 4294967295n);
  assert.equal(cells.getBigUint64(8 * 4194303, true), 4294967295n);
  reject("fn main()->unit{let x=pixel_load(1);}", /missing effect/);
  reject(
    "fn main()->unit needs{native}{let x=pixel_store(0,4294967296);}",
    /pixel value/,
  );
  reject(
    "fn main()->unit needs{native}{let x=pixel_load(pixel_capacity());}",
    /workspace index/,
  );
  reject(
    "fn main()->unit needs{native}{let x=pixel_store(18446744073709551615,1);}",
    /workspace index/,
  );
  reject("fn main()->unit{let x=pixel_capacity(2);}", /wrong argument count/);
  const { api } = compile(`
fn increment() -> unit needs {native} {
    let count=put_cell(0,wrap_add(cell(0),1));
    let copied=put_cell(1,count);
}
fn main()->unit needs{native}{
    increment();
    for i in range(8) {let x=packed_set(24+i,i+1);};
    let y=put_cell(2,packed_word(25));
    let a=packed_set(33554431,255);
    let b=put_cell(5,cell(4194303));
    let c=put_cell(6,packed_get(33554431));
    let d=put_cell(7,packed_word(33554424));
    let e=put_cell(8,a);
}
`);
  assert.equal(api.memory.buffer.byteLength, 514 * 65536);
  const view = new DataView(api.memory.buffer, 131072);
  const at = (i) => view.getBigUint64(8 * i, true);
  assert.equal(at(0), 0n);
  assert.equal(api.main(), undefined);
  assert.equal(at(0), 1n);
  assert.equal(at(1), 1n);
  assert.equal(at(2), 0x0008070605040302n);
  assert.equal(at(3), 0x0807060504030201n);
  assert.equal(at(5), 0xff00000000000000n);
  assert.equal(at(6), 255n);
  assert.equal(at(7), at(5));
  assert.equal(at(8), 255n);
  view.setBigUint64(0, 41n, true);
  api.main();
  assert.equal(at(0), 42n);
  assert.equal(
    compile("fn main()->unit needs{native}{}").api.memory,
    undefined,
  );
  reject("fn main()->unit{let x=cell(0);}", /missing effect/);
  reject(
    "fn x()->u64 needs{native}{1} export fn f()->u64{x()}",
    /missing effect/,
  );
  reject("fn main()->unit needs{fs}{}", /unsupported effect/);
  reject("fn main()->unit needs{native,native}{}", /duplicate effect/);
  for (const expr of [
    "cell(4194304)",
    "cell(cell(0))",
    "put_cell(18446744073709551615,1)",
    "packed_set(33554432,1)",
    "packed_word(33554425)",
    "packed_get(33554432)",
  ]) {
    reject(`fn main()->unit needs{native}{let x=${expr};}`, /workspace index/);
  }
  reject(
    "fn main()->unit needs{native}{let b=packed_set(0,256);}",
    /byte value/,
  );
}
