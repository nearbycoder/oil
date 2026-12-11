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
  const bytesApi = compile(`
    export fn get(data:bytes,i:u64,fallback:u64)->u64{byte_or(data,i,fallback)}
    export fn same(a:bytes,b:bytes)->bool{equal(a,b)}
    export fn read_pair(data:bytes)->u64{byte_or(data,0,0)*256+byte_or(data,1,0)}
    export fn is_oil(data:bytes)->bool{equal("Oil",data)}
    export fn nested(data:bytes,i:u64)->u64{
      byte_or(data,i,byte_or(data,2,777))
    }
  `).api;
  const buffer = new Uint8Array(bytesApi.memory.buffer);
  buffer.set([79, 105, 108, 0, 255]);
  assert.equal(bytesApi.is_oil(span(0, 3)), 1);
  assert.equal(bytesApi.is_oil(span(0, 4)), 0);
  assert.equal(bytesApi.read_pair(span(0, 3)), 79n * 256n + 105n);
  assert.equal(bytesApi.nested(span(0, 3), 42n), 108n);
  assert.equal(bytesApi.nested(span(0, 2), 42n), 777n);
  assert.equal(bytesApi.get(span(0, 5), 4n, 256n), 255n);
  assert.equal(bytesApi.get(span(0, 5), 3n, 256n), 0n);
  assert.equal(bytesApi.get(span(0, 5), 5n, 256n), 256n);
  assert.equal(bytesApi.get(span(0, 5), -1n, 999n), 999n);
  assert.equal(bytesApi.get(span(131072, 0), 0n, 999n), 999n);
  assert.equal(bytesApi.get(span(131071, 2), 0n, 999n), 999n);
  assert.equal(bytesApi.same(span(131072, 0), span(0, 0)), 1);
  buffer.set(buffer.subarray(0, 65536), 65536);
  assert.equal(bytesApi.same(span(0, 65536), span(65536, 65536)), 1);
  buffer[131071] = 1;
  assert.equal(bytesApi.same(span(0, 65536), span(65536, 65536)), 0);
  assert.equal(bytesApi.get(span(65536, 65536), 65535n, 999n), 1n);
  reject('export fn f()->bool{equal("a",true)}', /argument type mismatch/);
  reject('export fn f()->u64{byte_or("abc","x",0)}', /argument type mismatch/);
  reject('export fn f()->u64{byte_or("abc",0)}', /wrong argument count/);
  reject(
    'export fn f()->u64{byte_or("abc",4,18446744073709551615)+1}',
    /addition overflow/,
  );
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
