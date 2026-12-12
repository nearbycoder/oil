import assert from "node:assert/strict";

const high = 1n << 63n;
const max = (1n << 64n) - 1n;
const values = [0n, 1n, high - 1n, high, high + 1n, max - 1n, max];

// Calls between Oil functions must keep both pieces even when an export
// has a packed host interface. The first result stays live across calls.
const source = `
export fn combine(x:u64,y:u64,flags:u64,tag:bool)->u64 {
    let a:result=make(x,flags&1!=0);
    let b=pair(a,flags&4!=0,copy(make(y,flags&2!=0)),13);
    observe(b,tag)
}
export fn make(n:u64,failed:bool)->result { if failed {err(n)} else {ok(n)} }
fn copy(r:result)->result {r}
fn pair(a:result,swap:bool,b:result,bias:u64)->result {
    let first=try if swap {b} else {a};
    let second=try if swap {a} else {b};
    ok(wrap_add(wrap_sub(first,second),bias))
}
fn observe(r:result,tag:bool)->u64 {
    match r {ok(v){if tag {0} else {v}} err(e){if tag {1} else {e}}}
}
export fn spin(x:u64,count:u64,tag:bool)->u64 {
    observe(carry(ok(x),count),tag)
}
export fn carry(r:result,count:u64)->result {
    fold i in range(count&7) with state=r {
        match state {
            ok(v){err(wrap_add(v,1))}
            err(e){
                let held=try if i==1 {err(e)} else {copy(ok(e))};
                ok(wrap_sub(held,1))
            }
        }
    }
}
`;

// The service and each selected handler must execute exactly once. On
// failure try skips the write, leaving the original error for the caller.
const effects = `
fn service()->u64 needs{stdout}{write("service "); ${high}}
fn start(x:u64,s:u64)->result needs{stdout}{
    write("start ");
    if x==s {ok(x)} else {err(x)}
}
fn next(x:u64,s:u64)->result needs{stdout}{
    write("next ");
    ok(wrap_add(x,1))
}
fn retry(x:u64,s:u64)->result needs{stdout}{
    write("retry ");
    err(wrap_sub(x,1))
}
fn work(n:u64)->result needs{stdout}{
    let plan=recover(and_then(defer(start,n),next),retry);
    let value=try run(plan,service());
    write("done ");
    ok(value)
}
fn report(n:u64)->unit needs{stdout}{
    match work(n) {
        ok(v){write("ok "); print(v)}
        err(e){write("err "); print(e)}
    }
}
fn main()->unit needs{stdout}{report(${high}); report(${max})}
`;

function signatureTests(compile, reject, args) {
  // Sixteen result parameters occupy 32 Wasm slots. Fill the remaining
  // 32 slots with live copies, including the final tag and payload.
  const names = Array.from({ length: 16 }, (_, i) => "r" + i);
  const params = names.map((name) => name + ":result").join(",");
  const copies = names.map((name) => `let c${name}=${name};`).join("");
  const full = `export fn last(${params})->result{${copies}cr15}`;
  const packed = compile(full, undefined, args).api;
  assert.equal(packed.last(...Array(15).fill(0n), -1n), -1n);
  const flags = [...args, "--locations", "--wide-results"];
  const wide = compile(full, undefined, flags).api;
  assert.deepEqual(wide.last(...Array(15).fill([0, 0n]).flat(), 7, max), [1, -1n]);
  reject(full.replace("cr15}", "let extra=0;cr15}"), /too many local slots/, flags);

  // Argument checks still use Oil arity and range positions after a pair.
  const call = (value) => `
    fn check(r:result,n:u64[1..=2],b:bool)->result{if b {r} else {ok(n)}}
    export fn probe()->result{check(err(${max}),${value},true)}
  `;
  assert.deepEqual(compile(call(1), undefined, flags).api.probe(), [1, -1n]);
  reject(call(3), /argument outside declared range/, flags);
  reject(call("false"), /argument type mismatch/, flags);
}

export function wideTests(compile, reject) {
  for (const args of [[], ["--runtime"]]) {
    signatureTests(compile, reject, args);
    const packed = compile(source, undefined, args).api;
    const wide = compile(source, undefined, ["--wide-results", ...args]).api;
    for (const x of values) {
      for (const tag of [0, 1, -2]) {
        const pair = [Number(!!tag), BigInt.asIntN(64, x)];
        assert.deepEqual(wide.make(x, tag), pair);
        assert.deepEqual(wide.carry(tag, x, 0n), pair);
        if (x < high) {
          const word = BigInt.asIntN(64, x * 2n + BigInt(pair[0]));
          assert.equal(packed.make(x, tag), word);
          assert.equal(packed.carry(word, 0n), word);
        } else {
          assert.throws(() => packed.make(x, tag), WebAssembly.RuntimeError);
        }
      }
      for (const y of values) {
        for (let flags = 0n; flags < 8n; flags++) {
          const swap = flags & 4n;
          const [a, b] = swap ? [y, x] : [x, y];
          const failed = flags & 3n;
          const firstFailed = flags & (swap ? 2n : 1n);
          const value = failed ? (firstFailed ? a : b) : a - b + 13n;
          for (const api of [packed, wide]) {
            assert.equal(api.combine(x, y, flags, 0), BigInt.asIntN(64, value));
            assert.equal(api.combine(x, y, flags, 1), failed ? 1n : 0n);
          }
        }
      }

      // At i=1 the failed try skips recovery for just that iteration.
      let failed = false;
      let value = x;
      for (let n = 0n; n < 8n; n++) {
        const signed = BigInt.asIntN(64, value);
        assert.deepEqual(wide.carry(0, x, n), [Number(failed), signed]);
        assert.equal(packed.spin(x, n, 0), signed);
        assert.equal(packed.spin(x, n, 1), BigInt(failed));
        if (n !== 1n) {
          value += failed ? -1n : 1n;
          failed = !failed;
        }
      }
    }

    const output = [];
    compile(effects, (b) => output.push(b), args).api.main();
    assert.equal(
      Buffer.from(output).toString(),
      `service start next done ok ${high + 1n}\nservice start retry err ${max - 1n}\n`,
    );

    // Neither unwrapping path may assume the old 63-bit upper bound.
    for (const body of [
      "let v=try r; ok(v+1)",
      "match r {ok(v){ok(v+1)} err(e){r}}",
      "match r {ok(v){r} err(e){err(e+1)}}",
    ]) {
      reject(`fn f(r:result)->result{${body}} fn main()->unit{}`, /addition overflow/, args);
    }
  }
}
