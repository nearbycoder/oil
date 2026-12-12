import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";

const modes = [[], ["--runtime"]];

// Exercise type context all the way through a checked operation, a
// projection or a typed ok. Compare constants with their literal values.
const flow = `
  const N:u64=1+2;
  fn start()->[option<u64>;N]{
    fold k in range(2) with a=[none,none,none]{
      array_with(a,N-1,if k==0{none}else{some(0)},)
    }
  }
  fn copy(b:bool)->result<[option<u64>;N],u64>{
    if b{ok([none,some(1),none])}else{array_set([none,none,none],0,some(0))}
  }
  fn value(r:result<option<u64>,u64>)->result{
    let x=try r;
    match x{some(n){ok(n)} none{err(42)}}
  }
  export fn read(i:u64)->result{
    let r:result<option<u64>,u64>=array_get(array_with([none,none],1,some(0)),i,);
    value(r)
  }
  export fn edit(i:u64,x:u64)->result{
    let a=try copy(true);
    let b=try array_set(a,i,some(x),);
    value(array_get(b,i))
  }
  export fn fallback(i:u64,b:bool)->result{
    let r=if b{let a=try copy(false);array_get(a,i)}else{array_get(start(),i)};
    value(r)
  }
  fn pick(a:[option<u64>;2],x:option<u64>)->option<u64>{
    match a[1]{some(n){x} none{[none][0]}}
  }
  export fn names()->result{
    let a:option<u64>=array_with([none],0,none)[0];
    let array_with=[pick([none,none],a),some(0)];
    let some=some(41);let none=some(42);
    let array_set=array_with(array_with,1,[none,some][0]);
    let array_get=try array_set(array_set,0,none);
    value(array_get(array_get,1))
  }`;

function context(compile, compiler, args) {
  const { bytes, api } = compile(flow, undefined, args);
  assert.deepEqual(Object.keys(api), ["read", "edit", "fallback", "names"]);
  assert.deepEqual(bytes, Buffer.from(rebuild(compiler, Buffer.from(flow))));
  const literal = flow.replaceAll("N-1", "2").replaceAll(";N]", ";3]");
  assert.deepEqual(bytes, compile(literal, undefined, args).bytes);
  assert.equal(api.names(), 84n);
  const wide = compile(flow, undefined, [...args, "--wide-results"]).api;
  for (const i of [0n, 1n, 2n, 3n, 4294967297n, -(1n << 63n), -1n]) {
    const miss = [1, i];
    const empty = [1, 42n];
    assert.deepEqual(wide.read(i), i === 0n ? empty : i === 1n ? [0, 0n] : miss);
    const hit = i >= 0n && i < 3n;
    for (const x of [0n, -(1n << 63n), -1n]) {
      assert.deepEqual(wide.edit(i, x), hit ? [0, x] : miss);
    }
    for (const b of [0, 1]) {
      const present = i === (b ? 0n : 2n);
      assert.deepEqual(wide.fallback(i, b), hit ? (present ? [0, 0n] : empty) : miss);
    }
  }
}

// Visible helpers win even for arguments that look like builtins.
// Only the owner of a private declaration should see it.
function visibility(compile, compiler, args, tmp) {
  const caller = `
    export fn probe()->result{
      let a=array_with([none],later(),none);
      let b=try array_set(a,0,none);
      let x=try array_get(b,0);
      match x{some(n){ok(n)} none{err(1)}}
    }
    fn later()->u64{40}`;
  const helpers = `
    fn array_with(a:[option<u64>;1],i:u64,x:option<u64>)->[option<u64>;1]{[some(i)]}
    fn array_set(a:[option<u64>;1],i:u64,x:option<u64>)->result<[option<u64>;1],u64>{ok(a)}
    fn array_get(a:[option<u64>;1],i:u64)->result<option<u64>,u64>{
      match a[0]{some(n){ok(some(wrap_add(n,2)))} none{err(2)}}
    }`;
  for (const source of [caller + helpers, helpers + caller]) {
    const { api, bytes } = compile(source, undefined, args);
    assert.equal(api.probe(), 84n);
    assert.deepEqual(bytes, compile(source.replaceAll("array_", "custom_"), undefined, args).bytes);
    assert.deepEqual(bytes, Buffer.from(rebuild(compiler, Buffer.from(source))));
  }
  const owner = join(tmp, "option-owner.oil");
  const other = join(tmp, "option-other.oil");
  writeFileSync(owner, caller + helpers.replaceAll("fn array_", "private fn array_"));
  writeFileSync(other, `export fn builtin()->result{
    let a=array_with([some(1)],0,none);
    let b=try array_set(a,0,some(9));
    let x=try array_get(b,0);
    match x{some(n){ok(n)} none{err(0)}}
  }`);
  for (const paths of [[owner, other], [other, owner]]) {
    const { api } = compile("", undefined, [...args, ...paths]);
    assert.equal(api.probe(), 84n);
    assert.equal(api.builtin(), 18n);
  }
}

function capacity(compile, reject, compiler, args) {
  // Six copies plus the two parameters fill 64 slots. Read and update
  // computed arrays without any caller temporaries.
  const copies = Array.from({length:6}, (_, i) => `let c${i}=a;`).join("");
  const source = `
    fn full(a:[option<u64>;4],b:[option<u64>;4])->result<option<u64>,u64>{
      ${copies}
      array_get(array_with((c5),2,array_with((b),0,none)[3]),2)
    }
    fn set(a:[option<u64>;4],b:[option<u64>;4])->result<[option<u64>;3],u64>{
      ${copies}
      array_set([c5[0],none,none],1,(b)[2])
    }
    export fn probe(n:u64)->result{
      let a:[option<u64>;4]=[none,some(0),some(n),none];
      let x=try set(a,a);
      let v=try full(a,[none,none,none,x[1]]);
      match v{some(z){ok(z)} none{err(1)}}
    }`;
  const { api, bytes } = compile(source, undefined, args);
  assert.equal(api.probe(42n), 84n);
  assert.deepEqual(bytes, Buffer.from(rebuild(compiler, Buffer.from(source))));
  reject(source.replace(copies, copies + "let extra=0;"), /too many local slots/, args);
  reject(source.replace("b:[option<u64>;4]", "b:[option<u64>;4],x:bool"), /too many argument slots/, args);
}

function failures(reject, compiler) {
  const cases = [
    ["fn f@<T>(x:[option<T>;1])->unit{}", "generic functions are unsupported"],
    ["fn f(x:option<@[option<u64>;1]>)->unit{}", "invalid option payload type"],
    ["fn f(x:result<u64,@option<bool>>)->unit{}", "invalid result payload type"],
    ["fn f(x:result<u64,@[option<bool>;1]>)->unit{}", "invalid result payload type"],
    ["fn f(x:result<@[option<bool>;1],bool>)->unit{}", "invalid result payload type"],
    ["fn f(x:result<[option<bool>;1],@u64[0..=1]>)->unit{}", "invalid result payload type"],
    ["fn f(x:[option<u64>;@f()])->unit{}", "call in constant expression"],
    ["fn f()->unit{let a=[@none,some(0)];}", "cannot infer option payload"],
    ["fn f()->unit{let x=array_get([@none],0);}", "cannot infer option payload"],
    ["fn f()->unit{let x=array_set([@none],0,some(1));}", "cannot infer option payload"],
    ["fn f()->unit{let x=array_with([@none],0,some(1));}", "cannot infer option payload"],
    ["fn f()->unit{let a=[some(0),@some(true)];}", "mixed array element types"],
    ["fn f()->unit{let a=[some(false),@false];}", "mixed array element types"],
    ["fn f()->unit{let a=if true{[some(false)]}else{[some(0)]}@;}", "branches have different types"],
    ["fn f()->unit{let a=fold i in range(2) with v=[some(0)]{[some(true)]}@;}", "fold type changed"],
    ["fn f(a:[option<bool>;1])->unit{} fn g()->unit{@f([some(0)])}", "array argument mismatch"],
    ["fn f()->unit{let v:result<option<u64>,u64>=array_set([some(0)],0,none)@;}", "binding type mismatch"],
    ["fn f()->unit{let v:result<[option<u64>;1],u64>=array_get([some(0)],0)@;}", "binding type mismatch"],
    ["fn f()->unit{let v:result<[u64;2],u64>=array_set([some(0)],0,none)@;}", "binding type mismatch"],
    ["fn f()->unit{let v:result<option<bool>,u64>=array_get([some(0)],0)@;}", "binding type mismatch"],
    ["fn f()->unit{let v=[some(0)];v[0]@=none;}", "arrays are immutable"],
    ["fn f()->unit{let i=0;let x=[some(1)][@i];}", "unknown constant"],
    ["fn f()->unit{let x=array_with([some(1)],@f(),none);}", "call in constant expression"],
    ["fn f()->unit{let x=array_set([some(1)],1,some(@cell(0)));}", "missing effect"],
    ["fn f()->unit{let x=array_set([some(1)],1,some(@f()));}", "recursive call cycle"],
    ["fn f()->unit{let x=array_get([some(1)],@some(0));}", "array index must be u64"],
    ["fn f()->unit{let x=array_set([some(1)],@false,none);}", "array index must be u64"],
    ["fn f()->unit{let x=@try [some(0)][0];}", "try expects result"],
    ["fn f()->u64{match [some(1)][0]{some(n){9@/n} none{0}}}", "possible division by zero"],
    ["fn f()->unit{for i in range(2){let a=array_with([some(0),none],0,if true{@break;none}else{none});}}",
      "loop control with pending operands"],
    ["export fn f(x:[option<bool>;2]@)->unit{}", "export requires scalar parameters"],
    ["export fn f()->[option<bool>;2]@{[none,none]}", "export requires scalar return"],
    ["export fn f()->@result<[option<bool>;1],u64>{ok([none])}",
      "cannot export typed result: host ABI requires result<u64, u64>"],
  ];
  for (const t of ["i64", "u8", "slice", "u64[1..=2]", "option<u64>", "result", "[u64;1]"]) {
    cases.push([`fn f(x:[option<@${t}>;1])->unit{}`, "invalid option payload type"]);
  }
  for (const [t, value, wrong] of [["u64","0","false"], ["bool","false",'""'], ["bytes",'""',"0"]]) {
    const row = `[option<${t}>;4]`;
    for (const n of ["0", "1+4", "18446744073709551615"]) {
      cases.push([`fn f(a:[option<${t}>;@${n}])->unit{}`, "option array length must be 1..4"]);
    }
    cases.push(
      [`fn f()->unit{let x=[some(${value}),none,none,none,@none];}`, "option array literal exceeds 4 elements"],
      [`fn f(a:${row})->unit{let r=array_set(@a,0,none);}`, "array_set result supports at most 3 option elements"],
      [`fn f(a:result<@${row},u64>)->unit{}`, "invalid result payload type"],
      [`fn f(a:${row})->unit{let x=a[@2*2];}`, "array index out of bounds"],
      [`fn f(a:${row})->unit{let x=array_with(a,@4,none);}`, "array index out of bounds"],
    );
    for (const op of ["array_set", "array_with"]) {
      for (const x of [value, `some(${wrong})`]) {
        cases.push([`fn f()->unit{let x=${op}([some(${value})],0,@${x});}`, "array replacement type mismatch"]);
      }
    }
  }
  for (const [marked, message] of cases) {
    const source = marked.replace("@", "") + "fn main()->unit{}";
    const offset = marked.indexOf("@");
    const error = `${message} ${offset}`;
    for (const args of modes) reject(source, error + "\n", args);
    assert.throws(() => rebuild(compiler, Buffer.from(source)),
      e => e instanceof SyntaxError && e.message === error && e.offset === offset);
  }
}

export function optionArrayTests(compile, reject, tmp, compiler) {
  for (const args of modes) {
    context(compile, compiler, args);
    visibility(compile, compiler, args, tmp);
    capacity(compile, reject, compiler, args);
  }
  failures(reject, compiler);
}
