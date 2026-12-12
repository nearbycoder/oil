import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

export function tryTests(compile, reject, nativeOutput) {
  const expected = readFileSync(nativeOutput);
  for (const args of [[], ["--runtime"]]) {
    // Use the Linux fixture unchanged. Its trace checks that a deferred
    // service runs once or is skipped, and a failed fold still iterates.
    const output = [];
    compile("", (b) => output.push(b), [
      ...args,
      "../../tests/try/bindings.oil",
    ]).api.main();
    assert.deepEqual(Buffer.from(output), expected);

    // The parenthesized operand isn't a recursive call to the function
    // named try, but the fold initializer calls it. An error in a match
    // arm exits only that arm.
    const { api } = compile(`
fn try(r:result)->result { let n=try (r); ok(n) }
export fn choose(first:result,second:result)->result {
    let a=try first;
    let b=try second;
    fold i in range(1) with acc=try(ok(a & b)) { acc }
}
export fn inspect(first:result,second:result)->u64 {
    let status=match first {
        ok(value){let extra=try second; ok(value & extra)}
        err(code){let extra=try second; err(code & extra)}
    };
    match status { ok(payload){payload} err(code){sat_add(code,1)} }
}
`, undefined, args);
    const mask = (1n << 64n) - 1n;
    const tags = [0n, 1n, 84n, 85n, 1n << 63n, mask - 1n, mask];
    for (const a of tags) {
      for (const b of tags) {
        const chosen = a & 1n ? a : b & 1n ? b : a & b;
        assert.equal(BigInt.asUintN(64, api.choose(a, b)), chosen);
        const status = b & 1n ? b : (a & b) | (a & 1n);
        assert.equal(
          BigInt.asUintN(64, api.inspect(a, b)),
          (status >> 1n) + (status & 1n),
        );
      }
    }

    // Two slots for the parameter, then just one per try binding.
    const chain = (n) =>
      "export fn full(r:result)->result{" +
      Array.from({ length: n }, (_, i) =>
        `let v${i}=try ${i ? `ok(v${i - 1})` : "r"};`,
      ).join("") + `ok(v${n - 1})}`;
    const full = compile(chain(62), undefined, args).api.full;
    assert.equal(full(84n), 84n);
    assert.equal(full(-1n), -1n);
    reject(chain(63), /too many local slots/, args);

    const annotated = /try binding cannot have a type annotation/;
    const wrongTail = /block containing try must return result/;
    for (const [source, message] of [
      ["fn f()->result{let x=try 1;ok(x)}", /try expects result/],
      ["fn f()->result{let x=try f();ok(x)}", /recursive call cycle/],
      ["fn f()->result{let x=try ok(1) ok(x)}", /^; 31\n$/],
      ["fn f()->result{let x:u64=try ok(1);ok(x)}", annotated],
      ["fn f()->result{let x:u64[0..=5]=try ok(1);ok(x)}", annotated],
      ["fn try(r:result)->result{let x:u64=try (r);ok(x)}", annotated],
      ["fn try(r:result)->result{let x:u64[0..=5]=try (r);ok(x)}", annotated],
      ["fn f(r:result)->result{let x=try r;let y:u64[0..=5]=x;ok(y)}", /binding outside declared range/],
      ["fn f()->unit{let x=try ok(1);}", wrongTail],
      ["fn f()->u64{let x=try ok(1);x}", wrongTail],
      ["fn f()->result{let y=if true{let x=try ok(1);x}else{0};ok(y)}", wrongTail],
      ["fn f(x:result)->result{let x=try x;ok(x)}", /duplicate binding/],
      ["fn f()->result{let y=if true{let x=try ok(1);ok(x)}else{err(2)};ok(x)}", /unknown binding/],
      ["fn f(r:result)->result{let x=try r;ok(x+1)}", /addition overflow/],
      [`fn f()->result{let x=try read();ok(x)}
        fn read()->result needs{native}{ok(cell(0)&255)}`, /missing effect/],
      [`fn f()->result{let x=try run(defer(h,0),true);ok(x)}
        fn h(x:u64,s:bool)->result needs{stdout}{print(x);ok(1)}`, /missing effect for run/],
      ["fn f()->result{let x=try err(1);print(x);ok(x)}", /missing effect/],
    ]) reject(source + " fn main()->unit{}", message, args);
  }
}
