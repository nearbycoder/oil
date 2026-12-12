import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { basename, join } from "node:path";
import { runInNewContext } from "node:vm";

function shared(compile, reject, args, tmp, corpus) {
  for (const { path, output } of corpus.programs) {
    let source = readFileSync(path, "utf8");
    if (basename(path) === "control.oil" && !args.includes("--runtime")) {
      // Keep the final eight iterations, including continue and break.
      reject(source, /range must be bounded by 65536/, args);
      source = source.replace("for i in range(2000000) {", "for j in range(8) {let i=j+1999992;");
    }
    if (basename(path) === "matrix.oil") {
      // Wasm counts the saved tag and seven payload words in its 64
      // slots. Move one eight-word copy into the fallback, where it can
      // reuse those slots. The inner lone wildcard runs at all 64 live.
      reject(source, /too many local slots/, args);
      source = source.replaceAll("let copy5=p;\nmatch copy5", "match copy4")
        .replaceAll("_ { let row=", "_ { let copy5=p; let row=")
        .replaceAll("match p { _", "match copy5 { _");
      reject(source.replace("match copy5 { _", "let extra=0; match copy5 { _"), /too many local slots/, args);
    }
    const bytes = [];
    const { api } = compile(source, b => bytes.push(b), args);
    runInNewContext("main()", { main: api.main }, { timeout: 15000 });
    assert.equal(Buffer.from(bytes).toString(), output, path);
  }
  const dest = join(tmp, "rejected-wildcard.wasm");
  for (const { file, message, byte, line, column } of corpus.diagnostics) {
    const reason = new RegExp(`^input 1:${line}:${column}: ${message} ${byte}\\n$`);
    reject("", reason, [...args, "--locations", file, "-o", dest]);
    assert(!existsSync(dest));
  }
}

function interactions(compile, reject, args) {
  // A named arm opens an else, then the guard falls through to none
  // for both a failed field comparison and an entirely untested tag.
  const source = `
    const ZERO:u64=1-1;
    const LIMIT:u64=2*3;
    record Row(total:u64, count:u8[ZERO..=LIMIT]);
    enum Reading { Value(Row), Cached(u64), Missing(bool) }
    fn choose(r:Reading)->option<u64>{
      match r {
        Reading.Cached(n) { some(n) }
        Reading.Value(row) if ZERO<row.count { some(row.total/row.count) }
        _ { none }
      }
    }
    fn read(r:Reading, backup:result<u64,bytes>)->result<u64,bytes>{
      match r {
        Reading.Missing(b) if b { err("empty") }
        _ {
          let n=try backup;
          match choose(r) { some(x){ok(x)} none{ok(n)} }
        }
      }
    }
    export fn probe(x:u64, kind:u64, fail:bool)->result{
      let r=if kind==0 {Reading.Cached(x)} else {
        if kind<=LIMIT {Reading.Value(Row(x,kind-1))} else {Reading.Missing(kind==7)}
      };
      match read(r,if fail {err("bad")} else {ok(42)}) {
        ok(n){ok(n)} err(s){err(len(s))}
      }
    }`;
  const { probe } = compile(source, undefined, [...args, "--wide-results"]).api;
  assert.deepEqual(probe(-1n, 0n, 0), [0, -1n]);
  assert.deepEqual(probe(-1n, 1n, 0), [0, 42n]);
  assert.deepEqual(probe(-1n, 6n, 0), [0, ((1n << 64n) - 1n) / 5n]);
  assert.deepEqual(probe(-1n, 7n, 1), [1, 5n]);
  assert.deepEqual(probe(-1n, 8n, 0), [0, 42n]);
  assert.deepEqual(probe(-1n, 8n, 1), [1, 3n]);
  reject(source.replace("_ { none }", "_ { some(false) }"), /match branches have different types/, args);
  reject("fn main()->unit{match some(0){none{} some(x){} _{}}}", /wildcard arm requires enum/, args);
}

export function wildcardTests(compile, reject, tmp) {
  const corpus = JSON.parse(readFileSync(join(tmp, "wildcards.json"), "utf8"));
  for (const args of [[], ["--runtime"]]) {
    shared(compile, reject, args, tmp, corpus);
    interactions(compile, reject, args);
  }
}
