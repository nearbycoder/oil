import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

export function sliceTests(compile, reject, native) {
  const end = 33554432n;
  const max = (1n << 64n) - 1n;
  for (const options of [[], ["--runtime"]]) {
    const stdout = [];
    compile(readFileSync("../../slices.oil"), b => stdout.push(b), options).api.main();
    assert.deepEqual(Buffer.from(stdout), readFileSync(native));
  }
  // Pure view calculations need no memory export. Exercise slices carried
  // through both a private signature and a changing fold accumulator.
  const pure = compile(`
    fn region(a:u64,n:u64)->slice{packed_slice(a,n)}
    export fn valid(a:u64,n:u64)->bool{slice_valid(region(a,n))}
    export fn narrow(n:u64)->u64{
      let child=fold i in range(3) with s=region(0,n) {
        subslice(s,1,sat_sub(slice_len(s),1))
      };
      slice_len(child)
    }
    export fn size()->u64{slice_len(packed_slice(0,8))+1}
  `).api;
  assert.equal(pure.memory, undefined);
  assert.equal(pure.valid(0n, 0n), 1);
  assert.equal(pure.valid(end, 0n), 1);
  assert.equal(pure.valid(end, 1n), 0);
  assert.equal(pure.valid(0n, max), 0);
  assert.equal(pure.narrow(9n), 6n);
  assert.equal(pure.narrow(1n), 0n);
  assert.equal(pure.size(), 9n);
  const api = compile(`
    fn unpack(r:result)->u64{match r {ok(v){v} err(e){sat_add(1000,e)}}}
    fn main()->unit needs{native}{
      let area:slice=packed_slice(cell(0),cell(1));
      let child=subslice(area,cell(2),cell(3));
      let valid=put_cell(6,if slice_valid(area){1}else{0});
      let good=put_cell(7,if slice_valid(child){1}else{0});
      let n=put_cell(8,slice_len(child));
      let before=put_cell(9,unpack(slice_get(child,cell(4))));
      let stored=put_cell(10,unpack(slice_put(child,cell(4),cell(5))));
      let after=put_cell(11,unpack(slice_get(child,cell(4))));
    }`).api;
  const cells = new BigUint64Array(api.memory.buffer, 131072, 12);
  const tail = new Uint8Array(api.memory.buffer, api.memory.buffer.byteLength - 128);
  const expected = new Uint8Array(128);
  for (const [at, n] of [
    [end - 128n, 128n], [end - 7n, 8n], [end - 1n, 1n], [end, 0n],
    [end, 1n], [max, 2n], [end - 1n, max],
  ]) {
    for (const [offset, length] of [
      [0n, n], [0n, 0n], [n, 0n], [max, 2n], [2n, max], [1n, n],
      [0n, 1n], [n ? n - 1n : 0n, 1n], [7n, 40n],
    ]) {
      for (const [index, value] of [
        [0n, 255n], [0n, 256n], [0n, max], [length ? length - 1n : 0n, 42n],
        [length, 0n], [max, 0n],
      ]) {
        cells.set([at, n, offset, length, index, value]);
        const valid = at + n <= end;
        const good = valid && offset + length <= n;
        const readable = good && index < length;
        const address = Number(at + offset + index - end + 128n);
        const before = readable ? BigInt(expected[address]) : good ? 1034n : 1022n;
        const writable = readable && value < 256n;
        const stored = writable ? value : good ? 1034n : 1022n;
        if (writable) expected[address] = Number(value);
        api.main();
        assert.deepEqual([...cells.slice(6)], [
          BigInt(valid), BigInt(good), good ? length : 0n, before, stored,
          writable ? value : before,
        ]);
        assert.deepEqual(tail, expected);
      }
    }
  }
  for (const [body, error] of [
    ["packed_slice(33554432,1)", /slice outside workspace/],
    [`packed_slice(${max},2)`, /slice outside workspace/],
    ["slice_get(0,0)", /argument type/],
    ["slice_put(packed_slice(0,1),0,true)", /argument type/],
    ["subslice(0,0,0)", /argument type/],
    ["slice_valid(0)", /argument type/],
    ["slice_len(\"abc\")", /argument type/],
    ["packed_slice(0,0)+1", /operand type/],
    ["packed_slice(0,0)==packed_slice(0,0)", /expected u64/],
    ["fold i in range(1) with s=packed_slice(0,2){0}", /fold type changed/],
  ]) reject(`fn main()->unit needs{native}{let s=${body};}`, error);
  reject("fn main()->unit{let s:slice=1;}", /binding type/);
  reject("fn main()->unit{let s=slice_get(packed_slice(0,1),0);}", /missing effect/);
  reject("fn main()->unit{let s=slice_put(packed_slice(0,1),0,0);}", /missing effect/);
  reject("export fn f(s:slice)->bool{slice_valid(s)}", /cannot export slice/);
  reject("export fn f()->slice{packed_slice(0,1)}", /cannot export slice/);
  reject(`fn f(i:u64,s:slice)->result{ok(0)}
          fn main()->unit{let task=defer(f,1);}`, /expected handler/);
}
