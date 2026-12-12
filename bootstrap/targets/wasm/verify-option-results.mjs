import assert from "node:assert/strict";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";

const modes = [[], ["--runtime"]];
const max = "18446744073709551615";

// A concrete record with one option field has exactly the same payload.
// Compare complete modules, including the padding in err and none.
function flow(type, zero, other, display, wrapped) {
  const option = `option<${type}>`;
  const pair = `result<${wrapped ? "Box" : option},u64>`;
  const ok = value => wrapped ? `ok(Box(${value}))` : `ok(${value})`;
  const read = name => wrapped ? name + ".item" : name;
  return `
    ${wrapped ? `record Box(item:${option});` : ""}
    fn main()->unit needs{stdout}{
      show(${ok("some(" + zero + ")")});
      show(pick(true,${other}));
      show(pick(false,${other}));
      show(${ok("none")});
      show(err(0));
      show(err(${max}))
    }
    fn pick(present:bool,v:${type})->${pair}{
      ${ok("if present {some(v)} else {(none)}")}
    }
    fn show(r:${pair})->unit needs{stdout}{
      let a:${pair}=match relay(r){
        err(e){err(e)}
        ok(x){${ok(read("x"))}}
      };
      match a {
        ok(x){match ${read("x")} {none{print("missing")} some(v){write("=");print(${display})}}}
        err(e){write("!");print(e)}
      }
    }
    fn relay(r:${pair})->${pair} needs{stdout}{
      let copy=trace(r);
      let x=try copy;
      write("+");
      fold i in range(2) with acc=${ok(read("x"))}{
        let y=try acc;
        ok(y)
      }
    }
    fn trace(r:${pair})->${pair} needs{stdout}{write(".");r}`;
}

function layouts(compile, compiler) {
  for (const [type, zero, other, display, first, second] of [
    ["u64", "0", max, "v", "0", max],
    ["bool", "false", "true", "if v {1} else {0}", "0", "1"],
    ["bytes", '""', '"λOil"', "v", "", "λOil"],
  ]) {
    const expected = `.+=${first}\n.+=${second}\n.+missing\n.+missing\n.!0\n.!${max}\n`;
    const images = [false, true].map(wrapped => {
      const source = flow(type, zero, other, display, wrapped);
      const image = Buffer.from(rebuild(compiler, Buffer.from(source)));
      for (const args of modes) {
        const output = [];
        const { api, bytes } = compile(source, b => output.push(b), args);
        assert.deepEqual(bytes, image);
        assert.deepEqual(Object.keys(api), ["main"]);
        api.main();
        assert.equal(Buffer.from(output).toString(), expected);
      }
      return image;
    });
    assert.deepEqual(images[0], images[1], type);
  }
}

// Change the success width on both sides of try. Failure must skip only
// the inferred branch, even when the error has its high bit set.
const bridge = `
  fn lift(input:result,missing:bool)->result<option<u64>,u64>{
    let n=try input;
    ok(if missing {none} else {some(n)})
  }
  export fn probe(input:result,missing:bool)->result{
    let branch=if missing {
      let n=try input;
      lift(ok(n),true)
    } else {lift(input,false)};
    let value=try branch;
    match value {some(n){ok(n)} none{err(42)}}
  }
  export fn word(n:u64,failed:bool)->u64{
    match probe(if failed {err(n)} else {ok(n)},false) {ok(x){x} err(e){e}}
  }`;

function calls(compile, reject, compiler, args) {
  const wide = [...args, "--wide-results"];
  const { probe } = compile(bridge, undefined, wide).api;
  const { api: packed, bytes } = compile(bridge, undefined, args);
  assert.deepEqual(bytes, Buffer.from(rebuild(compiler, Buffer.from(bridge))));
  for (const n of [0n, 1n, (1n << 63n) - 1n, -(1n << 63n), -1n]) {
    assert.deepEqual(probe(0, n, 0), [0, n]);
    assert.deepEqual(probe(0, n, 1), [1, 42n]);
    for (const missing of [0, 1]) assert.deepEqual(probe(1, n, missing), [1, n]);
    for (const failed of [0, 1]) assert.equal(packed.word(n, failed), n);
    if (n >= 0n) {
      assert.equal(packed.probe(n * 2n, 0), BigInt.asIntN(64, n * 2n));
      assert.equal(packed.probe(n * 2n, 1), 85n);
      assert.equal(packed.probe(n * 2n + 1n, 1), BigInt.asIntN(64, n * 2n + 1n));
    }
  }
  for (const type of ["u64", "bool", "bytes"]) {
    const pair = `result<option<${type}>,u64>`;
    for (const flags of [args, wide]) {
      reject(`export fn f(x:${pair})->unit{}`, /cannot export typed result/, flags);
      reject(`export fn f()->${pair}{ok(none)}`, /cannot export typed result/, flags);
    }
  }
}

// Change the inner type without changing the Wasm layout. Keep a snapshot
// alive across a later write, and distinguish it from absence and failure.
function snapshot(compile, reject, compiler) {
  const source = `
    fn take(r:result<option<bool>,u64>)->result<option<bytes>,u64> needs{native}{
      let flag=try r;
      match flag {
        some(b){ok(some(bytes_from_cells(0,if b {1} else {2})))}
        none{ok(none)}
      }
    }
    fn main()->unit needs{native,stdout}{
      let first=put_cell(0,65);
      let a=put_cell(1,255);
      let saved=take(ok(some(false)));
      let b=put_cell(1,42);
      match saved {ok(x){match x {some(s){write(s)} none{write("-")}}} err(e){print(e)}}
    }`;
  reject(source, /requires --runtime/);
  const out = [];
  const { api, bytes } = compile(source, b => out.push(b), ["--runtime"]);
  assert.deepEqual(bytes, Buffer.from(rebuild(compiler, Buffer.from(source))));
  api.main();
  assert.deepEqual(out, [65, 255]);
}

function capacity(compile, reject, args) {
  // Eight two-word payloads fit. Only the outer tags are free.
  const pair = "result<option<u64>,u64>";
  const params = Array.from("abcdefgh", key => key + ":" + pair).join(",");
  const source = `
    fn last(${params})->${pair}{h}
    fn full(r:${pair})->${pair}{
      ${Array.from({length:30}, (_, i) => `let x${i}=try r;`).join("")}
      ok(x29)
    }
    export fn read(n:u64)->result{
      let a=try full(last(${"ok(none),".repeat(7)}ok(some(n))));
      match a {some(x){ok(x)} none{err(0)}}
    }`;
  assert.deepEqual(compile(source, undefined, [...args, "--wide-results"]).api.read(-1n), [0, -1n]);
  reject(source.replace(params, params + ",i:u64"), /too many argument slots/, args);
  // Three parameter slots, thirty option bindings and one scratch word.
  reject(source.replace("ok(x29)", "let extra=0;ok(x29)"), /too many local slots/, args);
}

function failures(reject, compiler) {
  const a = "result<option<u64>,u64>", b = "result<option<bool>,u64>";
  const invalid = "invalid result payload type";
  for (const [marked, message] of [
    ...["bool", "bytes", "slice", "u8", "option<bool>", "result", "[u64;2]"].map(error =>
      [`fn f()->result<@option<u64>,${error}>{ok(none)}`, invalid]),
    ["fn f()->result<option<u64>,@u64[1..=2]>{ok(none)}", invalid],
    ["fn f()->result<u64,@option<bytes>>{ok(0)}", invalid],
    ["fn f()->result<@result<option<u64>,u64>,u64>{err(1)}", invalid],
    ["record Box(v:u64);fn f()->result<@option<bool>,Box>{ok(none)}", invalid],
    ...["slice", "u8", "i64", "unit", "u64[1..=2]", "option<u64>", "result", "[u64;2]"].map(type =>
      [`fn f()->result<option<@${type}>,u64>{err(0)}`, "invalid option payload type"]),
    [`fn f()->${a}{@ok(some(false))}`, "result payload type mismatch"],
    [`fn f()->${a}{@ok(0)}`, "result payload type mismatch"],
    [`fn f()->${a}{@err(some(1))}`, "result payload type mismatch"],
    [`fn f()->${a}{err(@none)}`, "cannot infer option payload"],
    [`fn f()->${a}{let r=ok(@none);r}`, "cannot infer option payload"],
    [`fn f(r:${a})->${b}{r}@`, "return type mismatch"],
    [`fn f(r:${a})->unit{let x:${b}=r@;}`, "binding type mismatch"],
    [`fn f(r:${a},s:${b})->unit{let x=if true{r}else{s}@;}`, "branches have different types"],
    [`fn f(r:${a})->unit{}fn g(s:${b})->unit{f(@s)}`, "result argument mismatch"],
    [`record Box(v:option<u64>);fn f(x:result<Box,u64>)->unit{}fn g(r:${a})->unit{f(@r)}`,
      "result argument mismatch"],
    [`fn f(r:${a})->result<u64,bool>{let x=@try r;ok(0)}`, "try error type mismatch"],
    [`fn f(r:${a})->result{let x=try r;let n=@try x;ok(n)}`, "try expects result"],
    [`fn f(r:${a})->result{let x=try r;match x{some(n){ok(1@/n)}none{err(1)}}}`, "possible division by zero"],
    [`fn f(r:${a})->${a}{let a:${a}=@try (r);a}`, "try binding cannot have a type annotation"],
  ]) {
    const source = marked.replace("@", "") + "fn main()->unit{}";
    const offset = marked.indexOf("@");
    const expected = `${message} ${offset}`;
    for (const args of modes) reject(source, expected + "\n", args);
    assert.throws(() => rebuild(compiler, Buffer.from(source)),
      e => e instanceof SyntaxError && e.message === expected && e.offset === offset);
  }
}

export function optionResultTests(compile, reject, compiler) {
  layouts(compile, compiler);
  failures(reject, compiler);
  snapshot(compile, reject, compiler);
  for (const args of modes) {
    calls(compile, reject, compiler, args);
    capacity(compile, reject, args);
  }
}
