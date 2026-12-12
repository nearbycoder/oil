import assert from "node:assert/strict";

export function runtimeTests(compile, reject) {
  const runtime = ["--runtime"];
  const repeated = `
fn should_continue() -> bool needs { native } {
  let checks=put_cell(1,wrap_add(cell(1),1));
  cell(0)<cell(2)
}
fn main() -> unit needs { native } {
  while should_continue() {
    let counter = put_cell(0,wrap_add(cell(0),1));
    if counter == 1 {
      while cell(3)<10 {
        let inner=put_cell(3,wrap_add(cell(3),1));
      }
    }
  }
}`;
  reject(repeated, /while requires --runtime/);
  const loop = compile(repeated, undefined, runtime).api;
  const state = new BigUint64Array(loop.memory.buffer, 131072, 4);
  loop.main();
  assert.deepEqual(Array.from(state), [0n, 1n, 0n, 0n]);
  state[2] = 1000000n;
  loop.main();
  assert.deepEqual(Array.from(state), [1000000n, 1000002n, 1000000n, 10n]);
  reject("fn main()->unit{while 1 {}}", /expected bool condition/, runtime);
  reject("fn main()->unit{while false {2}}", /while requires unit/, runtime);
  reject("fn main()->unit{while cell(0)>0 {}}", /missing effect/, runtime);
  reject(
    "fn main()->unit{while false {let inner=0;};let x=inner;}",
    /unknown binding/,
    runtime,
  );
  const { api } = compile(`
fn act(n:u64,yes:bool)->result{if yes {ok(n&127)} else {err(7)}}
fn increment(n:u64,yes:bool)->result{ok((n&127)+1)}
fn translate(n:u64,yes:bool)->result{err((n&127)+2)}
export fn deferred(n:u64,yes:bool)->result{
  let start=defer(act,n);
  let retry=recover(start,translate);
  run(and_then(retry,increment),yes)
}
fn with_service(n:u64,s:bytes)->result{ok(len(s))}
export fn run_text()->result{run(defer(with_service,9),"text")}
fn count(n:u64,b:u64)->result{ok(b & 255)}
export fn run_count()->result{run(defer(count,1),52)}
`);
  assert.equal(api.deferred(1n, 1), 4n);
  assert.equal(api.deferred(1n, 0), 19n);
  assert.equal(api.run_text(), 8n);
  assert.equal(api.run_count(), 104n);
  const native = "fn task(n:u64,b:bool)->result needs{native}{ok(1)}";
  for (const [body, message] of [
    ["run(defer(task,1),true)", /missing effect/],
    ["run(defer(task,1),5)", /wrong service/],
    ["run(1,true)", /expected a deferred/],
    ["run(defer(task,true),true)", /expected u64 input/],
    ["run(defer(missing,1),true)", /expected handler/],
    ["run(and_then(defer(task,1),other),true)", /mismatched service/],
  ])
    reject(
      native +
        "fn other(n:u64,s:bytes)->result{ok(0)} export fn bad()->result{" +
        body +
        "}",
      message,
      runtime,
    );
  let chain = "defer(task,1)";
  for (let i = 0; i < 32; i++) chain = "and_then(" + chain + ",task)";
  reject(
    native + "fn main()->unit needs{native}{let x=run(" + chain + ",true);}",
    /effect limit/,
    runtime,
  );
  const output = [];
  const src = `fn main()->unit needs{native,stdout}{
    let start=cell(0);
    let count=cell(1);
    let sent=write_cells(start,count);
  }`;
  reject(src, /requires --runtime/);
  const send = compile(src, (b) => output.push(b), runtime).api;
  const input = new BigUint64Array(send.memory.buffer, 131072);
  input[0] = 4194302n;
  input[1] = 2n;
  input[4194302] = 0x127n;
  input[4194303] = 0n;
  send.main();
  assert.deepEqual(output, [39, 0]);
  input[0] = 4194304n;
  input[1] = 0n;
  send.main();
  for (const [start, n] of [
    [4194305n, 0n],
    [4194304n, 1n],
    [4194303n, 2n],
    [0n, 4097n],
    [0n, 1n << 63n],
  ]) {
    input[0] = start;
    input[1] = n;
    assert.throws(() => send.main(), WebAssembly.RuntimeError);
    assert.deepEqual(output, [39, 0]);
  }
  const dynamic = `fn main()->unit needs{native}{
    let n=cell(0);
    let value=cell(1);
    let stored=put_cell(n,value);
    let v=put_cell(2,cell(n));
    let k=packed_set(31,value);
  }`;
  reject(dynamic, /unproved workspace/);
  const checked = compile(dynamic, undefined, runtime).api;
  const cells = new BigUint64Array(checked.memory.buffer, 131072);
  cells[0] = 4194303n;
  cells[1] = 239n;
  checked.main();
  assert.equal(cells[2], 239n);
  cells[1] = 256n;
  assert.throws(() => checked.main(), WebAssembly.RuntimeError);
  for (const n of [4194304n, 1n << 32n, (1n << 64n) - 1n]) {
    cells[0] = n;
    cells[1] = 1n;
    assert.throws(() => checked.main(), WebAssembly.RuntimeError);
    assert.equal(cells[0], n);
  }
  const spans = compile(
    "export fn sum(n:u64)->u64{fold i in range(n) with total=0{wrap_add(total,i)}}",
    undefined,
    runtime,
  ).api;
  assert.equal(spans.sum(100000n), 4999950000n);
  assert.throws(() => spans.sum(16777217n), WebAssembly.RuntimeError);
  reject(
    "fn main()->unit needs{native}{let x=cell(4194304);}",
    /unproved workspace/,
    runtime,
  );
  reject(
    "fn main()->unit needs{native}{let x=fault(0,0);}",
    /argument type/,
    runtime,
  );
  reject('fn main()->unit{let x=fault("fail",0);}', /missing effect/, runtime);
  const failed = compile(
    'fn main()->unit needs{native}{let ignored=fault("bad",1);}',
    undefined,
    runtime,
  );
  assert.throws(() => failed.api.main(), WebAssembly.RuntimeError);
}
