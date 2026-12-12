import assert from "node:assert/strict";

import { readFileSync } from "node:fs";
export function stdoutTests(compile, reject, nativeOutput, nativeEvent) {
  packedOutputTests(compile, reject, nativeEvent);
  const formatted = [];
  const { api: program } = compile(readFileSync("output.oil"), (b) =>
    formatted.push(b),
  );
  program.main();
  assert.deepEqual(Buffer.from(formatted), readFileSync(nativeOutput));
  const numbers = [0n, 1n, (1n << 64n) - 1n];
  for (let n = 10n; n < 1n << 64n; n *= 10n) numbers.push(n - 1n, n, n + 1n);
  const decimal = [];
  const { api: digits } = compile(
    "fn main()->unit needs{stdout}{" +
      numbers.map((n) => "print(" + n + ");").join("") +
      "}",
    (b) => decimal.push(b),
  );
  digits.main();
  assert.equal(Buffer.from(decimal).toString(), numbers.join("\n") + "\n");
  // One copy of each formatter handles all calls. Neither writer consumes a
  // source function slot or appears as a host-visible export.
  const repeated = compile(
    "fn main()->unit needs{stdout}{" + "print(0);".repeat(60) + "}",
    () => {},
  );
  assert(repeated.bytes.length < 650);
  const full = [];
  const helperSource = Array.from(
    { length: 255 },
    (_, i) => "fn u" + i + "()->u64 {42}",
  ).join("\n");
  const { api: hidden } = compile(
    helperSource +
      'fn main()->unit needs{stdout}{ write(u254()); print(" fn"); write(0) }',
    (b) => full.push(b),
  );
  assert.deepEqual(Object.keys(hidden), ["main"]);
  hidden.main();
  assert.equal(Buffer.from(full).toString(), "42 fn\n0");
  const empty = [];
  compile('fn main()->unit needs{stdout}{write("");print("")}', (b) =>
    empty.push(b),
  ).api.main();
  assert.deepEqual(empty, [10]);
  reject("fn main()->unit { print(5) }", /missing effect/);
  reject("fn main()->unit needs{stdout}{ write(false) }", /argument type/);
  reject("fn main()->unit needs{stdout}{ print(err(4)) }", /argument type/);
  reject("fn main()->unit needs{stdout}{ print(1,2) }", /wrong argument count/);
  reject(
    "fn main()->unit needs{stdout}{ let v=write(1); }",
    /cannot bind unit/,
  );
  const output = [];
  const sink = (b) => output.push(b);
  const helpers = Array.from(
    { length: 127 },
    (_, i) => "fn id" + i + "(n:u64)->u64 {n}",
  ).join("\n");
  const { api } = compile(
    helpers +
      `
export fn test(n:u64)->u64 { id126(n) }
fn send(value:u64)->unit needs{stdout,native} {
    let result = emit_byte (value);
    let status = emit_byte(result);
}
fn main()->unit needs{native,stdout}{
    send(test(18446744073709551615));
    send(256);
    for i in range(256) {send(i)}
}`,
    sink,
  );
  assert.equal(output.length, 0);
  assert.equal(api.test(79n), 79n);
  const expected = [
    255,
    0,
    0,
    0,
    ...Array.from({ length: 256 }, (_, i) => [i, 0]).flat(),
  ];
  api.main();
  assert.deepEqual(output, expected);
  api.main();
  assert.deepEqual(output, expected.concat(expected));
  compile(
    'fn main()->unit needs{stdout}{ let emit_byte = "emit_byte("; } // emit_byte(',
  );
  for (const effects of ["", "needs{stdout}", "needs{native}"]) {
    reject(
      "fn main()->unit " + effects + " {let v=emit_byte(3);}",
      /missing effect/,
    );
  }
  reject("fn main()->unit needs{native,stdout,stdout}{}", /duplicate effect/);
  reject(
    "fn main()->unit needs{native,stdout}{let v=emit_byte(true);}",
    /argument type/,
  );
  reject(
    "fn out()->unit needs{stdout}{} fn main()->unit{out()}",
    /missing effect/,
  );
  reject("export fn beep()->unit needs{stdout}{}", /export must be pure/);
}

function packedOutputTests(compile, reject, nativeEvent) {
  const runtime = ["--runtime"];
  const output = [];
  const sink = b => output.push(b);
  compile(readFileSync("event.oil"), sink, runtime).api.main();
  assert.deepEqual(output, [0, 255]);
  assert.deepEqual(Buffer.from(output), readFileSync(nativeEvent));
  output.length = 0;

  const src = `fn main()->unit needs{native,stdout}{
    match packed_write(cell(0),cell(1)) {
      ok(n){let saved=put_cell(2,n);}
      err(e){let failed=put_cell(2,sat_add(1000000,e));}
    }
  }`;
  const api = compile(src, sink, runtime).api;
  const args = new BigUint64Array(api.memory.buffer, 131072, 3);
  const bytes = new Uint8Array(api.memory.buffer, 131072);
  const end = BigInt(bytes.length);
  const block = Uint8Array.from({ length: 8193 }, (_, i) => i & 255);
  bytes.set(block, bytes.length - block.length);
  args.set([end - BigInt(block.length), BigInt(block.length)]);
  api.main();
  assert.equal(args[2], BigInt(block.length));
  assert.deepEqual(Uint8Array.from(output), block);
  output.length = 0;
  args.set([end, 0n]);
  api.main();
  assert.equal(args[2], 0n);
  for (const [start, count] of [
    [end, 1n], [end + 1n, 0n], [end - 1n, 2n], [1n << 32n, 1n], [-1n, 2n], [0n, -1n],
  ]) {
    args.set([start, count, 0n]);
    api.main();
    assert.equal(args[2], 1000022n);
  }
  assert.deepEqual(output, []);
  const stopped = compile(src, () => { throw new Error("host write failed"); }, runtime).api;
  new BigUint64Array(stopped.memory.buffer, 131072, 2).set([0n, 1n]);
  assert.throws(() => stopped.main(), /host write failed/);
  reject(src, /requires --runtime/);
  for (const caps of ["native", "stdout"]) {
    reject(`fn main()->unit needs{${caps}}{let n=packed_write(0,0);}`, /missing effect/, runtime);
  }
  reject(src.replace("cell(1)", "true"), /argument type/, runtime);
  reject(src.replace(",cell(1)", ""), /wrong argument count/, runtime);
  compile('fn main()->unit{let packed_write="packed_write(";}// packed_write(');
}
