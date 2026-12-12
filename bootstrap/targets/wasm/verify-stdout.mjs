import assert from "node:assert/strict";

import { readFileSync } from "node:fs";
export function stdoutTests(compile, reject, nativeOutput) {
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
