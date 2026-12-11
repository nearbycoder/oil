import assert from "node:assert/strict";

export function bytesTests(compile, reject) {
  const { api } = compile(String.raw`
fn choose(a:bytes,b:bytes,flag:bool)->bytes{if flag {a} else {b}}
export fn size(data:bytes)->u64{len(data)}
export fn pass(data:bytes)->bytes{data}
export fn label(flag:bool)->bytes{choose("油\n\r\t\\\"//","",flag)}
export fn twice()->u64{len(label(true)) * 2}
export fn known()->u64{24 / len("ν")}
`);
  const memory = new Uint8Array(api.memory.buffer);
  assert.equal(memory.length, 131072);
  assert.throws(() => api.memory.grow(1), RangeError);
  const literal = api.label(1);
  const expected = new TextEncoder().encode('油\n\r\t\\"//');
  assert.equal(literal, (BigInt(expected.length) << 32n) | 65536n);
  assert.deepEqual(memory.slice(65536, 65536 + expected.length), expected);
  assert.equal(api.twice(), BigInt(expected.length * 2));
  assert.equal(api.size(api.label(0)), 0n);
  assert.equal(api.known(), 12n);
  const span = (offset, n) => (BigInt(n) << 32n) | BigInt(offset);
  for (const handle of [
    span(0, 65536),
    span(65536, 65536),
    span(131072, 0),
    span(1, 42),
  ]) {
    assert.equal(api.pass(handle), handle);
    assert.equal(api.size(handle), handle >> 32n);
  }
  for (const handle of [
    span(0, 65537),
    span(65537, 65536),
    span(131073, 0),
    span(0xffffffff, 10),
    -1n,
  ]) {
    assert.equal(api.pass(handle), 0n);
    assert.equal(api.size(handle), 0n);
  }
  const privateData = compile('export fn n()->u64{len("abc")}').api;
  assert.equal(privateData.n(), 3n);
  assert.equal(privateData.memory, undefined);
  reject("export fn x()->u64{len(7)}", /argument type mismatch/);
  reject('export fn x()->u64{len("broken)}', /unterminated string/);
  reject('export fn x()->bytes{"\\x00"}', /invalid escape/);
  reject('export fn x()->bytes{"no\nnewlines"}', /invalid string byte/);
  reject("export fn memory(x:bytes)->u64{len(x)}", /reserved memory export/);
  reject('export fn x()->bool{"a"=="b"}', /expected u64/);
  reject('export fn x()->u64{1/len("")}', /division by zero/);
  reject(
    'export fn x()->bytes{fold i in range(1) with n="a"{n}}',
    /invalid accumulator/,
  );
}
