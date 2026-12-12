import assert from "node:assert/strict";

export function memoryTests(compile, reject) {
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
