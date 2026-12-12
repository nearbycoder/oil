import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { basename, join } from "node:path";

function shared(compile, reject, args, tmp, corpus) {
  for (const { path, output } of corpus.programs) {
    const actual = [];
    compile("", b => actual.push(b), [...args, path]).api.main();
    assert.equal(Buffer.from(actual).toString(), output, path);
  }

  // Generic records and borrow parameters stop at their syntax in Wasm.
  const reasons = new Map([
    ["bare-bytes.oil", /^expected scalar field /],
    ["field-alias.oil", /^\( /],
    ["fields-bad-T.oil", /^\( /],
    ["fields-bad-borrow-escape.oil", /^\( /],
    ["fields-bad-borrow-payload.oil", /^: /],
    ["fields-bad-duplicate.oil", /^duplicate field /],
    ["fields-bad-range.oil", /^argument outside declared range /],
    ["fields-bad-slots.oil", /^too many local slots /],
  ]);
  const dest = join(tmp, "rejected-record-option.wasm");
  for (const { path, message } of corpus.diagnostics) {
    if (message === "too many argument slots") {
      // Wasm allows 16 parameters occupying up to 64 physical slots.
      compile("", undefined, [...args, path]).api.main();
      continue;
    }
    const reason = reasons.get(basename(path)) ?? new RegExp("^" + message + " ");
    reject("", reason, [...args, path, "-o", dest]);
    assert(!existsSync(dest));
  }
}

function capacity(compile, reject, args) {
  const row = "record Row(a:option<u64>,b:option<bool>,c:option<bytes>,d:option<u64>);";
  const params = Array.from("abcdefg", k => k + ":Row").join(",");
  const value = 'Row(some(23),some(false),some(""),some(n))';
  const program = (param, arg, body) => row + `
    fn last(${params},${param})->option<u64>{${body}}
    export fn probe(n:u64)->u64{
      match last(${(value + ",").repeat(7)}${arg}){some(v){v} none{0}}
    }`;
  const source = program("h:Row", value, "h.d");
  const direct = compile(source, undefined, args);
  assert.equal(direct.api.probe(-1n), -1n);
  const ordered = source.replaceAll(value, 'Row(a:some(23),b:some(false),c:some(""),d:some(n))');
  assert.deepEqual(compile(ordered, undefined, args).bytes, direct.bytes);
  const reversed = source.replaceAll(value, 'Row(d:some(n),c:some(""),b:some(false),a:some(23))');
  assert.equal(compile(reversed, undefined, args).api.probe(-1n), -1n);

  // With all 64 slots live a copy and a leading projection still fit.
  // A later computed option and an inherited option each need two slots.
  assert.equal(compile(source.replace("h.d", "Row(..h).a"), undefined, args).api.probe(0n), 23n);
  reject(source.replace("h.d", "Row(..h).d"), /too many local slots/, args);
  reject(source.replace("h:Row", "h:Row,x:bool"), /too many local slots/, args);
  const tail = "record Tail(x:option<u64>,y:option<bool>,z:option<bytes>);";
  for (const expr of ["Row(..g).d", "Row(a:none,b:none,c:none,..g).d"]) {
    const test = tail + program("h:Tail", "Tail(none,none,none)", expr);
    assert.equal(compile(test, undefined, args).api.probe(-1n), -1n);
    reject(test.replace(expr, "let extra=0;" + expr), /too many local slots/, args);
  }
}

function fields(compile, reject, args) {
  // The option's inactive payload is zero. Moving a complete record
  // should emit exactly the same code as moving its scalar layout.
  const source = `
    record Pair(a:option<u64>,b:option<u64>);
    fn pass(p:Pair)->Pair{p}
    fn main()->unit{let r=pass(Pair(some(18446744073709551615),none));}`;
  const flat = source.replace("a:option<u64>,b:option<u64>", "ta:bool,a:u64,tb:bool,b:u64")
    .replace("some(18446744073709551615),none", "false,18446744073709551615,true,0");
  assert.deepEqual(compile(source, undefined, args).bytes, compile(flat, undefined, args).bytes);

  const row = "record Row(a:option<u64>,b:u8);";
  for (const [marked, message] of [
    ["let x=r.@missing;", "unknown field"],
    ["let x=Row(@missing:none,..r);", "unknown field"],
    ["let x=Row(a:@some(false),..r);", "record field type mismatch"],
    ["let x=Row(a:none,@a:none,..r);", "duplicate field"],
    ["let x=Row(a:none@);", "missing field"],
    ["r.a@=none;", "record fields are immutable"],
    ["let x=match Row(some(1),1).a{some(n){1@/n} none{0}};", "possible division by zero"],
  ]) {
    const input = row + "fn f(r:Row)->unit{" + marked + "}fn main()->unit{}";
    reject(input.replace("@", ""), `${message} ${input.indexOf("@")}\n`, args);
  }
}

// Use the final nominal ID on both sides of a result. Forward a seven-word
// error through try while changing the success from one word to seven.
function tagged(compile, reject, args) {
  const filler = Array.from({ length: 255 }, (_, i) => `record Pad${i}(x:u64);`).join("");
  const row = "record Row(mark:bool,text:option<bytes>,flag:option<bool>,n:option<u64>);";
  const source = filler + row + `
    fn convert(input:result<u64,Row>)->result<Row,Row>{
      let v=try input;
      ok(Row(false,none,some(false),some(v)))
    }
    export fn select(text:bytes,n:u64,failed:bool)->result{
      let value=convert(if failed {err(Row(true,some(text),some(true),none))} else {ok(n)});
      let row=match value {ok(x){x} err(e){e}};
      match row.flag {
        some(flag){
          if row.mark && flag {
            match row.text {some(s){err(byte_or(s,1,42))} none{err(0)}}
          } else {
            match row.n {some(x){ok(x)} none{ok(0)}}
          }
        }
        none {err(1)}
      }
    }`;
  const wide = [...args, "--wide-results"];
  const { api } = compile(source, undefined, wide);
  new Uint8Array(api.memory.buffer).set([0, 255]);
  assert.deepEqual(api.select(2n << 32n, -1n, 0), [0, -1n]);
  assert.deepEqual(api.select(2n << 32n, -1n, 1), [1, 255n]);
  assert.deepEqual(api.select(0n, -1n, 1), [1, 42n]);
  for (const flags of [args, wide]) {
    reject(row + "export fn f(r:Row)->unit{}", /cannot export record/, flags);
    reject(row + "export fn f()->result<Row,bool>{err(false)}", /cannot export typed result/, flags);
  }
}

export function recordOptionTests(compile, reject, tmp) {
  const corpus = JSON.parse(readFileSync(join(tmp, "record-options.json")));
  for (const args of [[], ["--runtime"]]) {
    shared(compile, reject, args, tmp, corpus);
    fields(compile, reject, args);
    capacity(compile, reject, args);
    tagged(compile, reject, args);
  }
}
