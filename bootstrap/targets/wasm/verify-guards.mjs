import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const dir = "../../tests/match-guards/";

function fixtures(compile, reject, args, tmp) {
  for (const name of ["order", "nested", "ranges", "loops"]) {
    // The two-million-iteration fixture needs the runtime range limit.
    if (name === "loops" && !args.includes("--runtime")) continue;
    const trace = [];
    const source = dir + "pass/" + name;
    const native = readFileSync(join(tmp, "guard-" + name));
    assert.deepEqual(native, readFileSync(source + ".out"), name);
    compile("", byte => trace.push(byte), [...args, source + ".oil"]).api.main();
    assert.deepEqual(Buffer.from(trace), native, name);
  }

  const failures = readFileSync(dir + "fail/expected.tsv", "utf8");
  for (const line of failures.trim().split("\n")) {
    const [name, reason] = line.split("\t");
    const message = {
      "after-coverage.oil": "too many match arms",
      "shadow.oil": "duplicate binding",
    }[name] ?? reason;
    reject("", new RegExp(message), [...args, dir + "fail/" + name]);
  }
}

// The parameters and five copies use 49 slots. The saved tag and payload
// use eight and each arm binds seven. Visit all eight tags, then reverse
// the order and interleave the remaining guards with other tags' fallbacks.
function interleaved(compile, reject, args) {
  const tags = Array.from({ length: 8 }, (_, i) => i);
  const fields = "a:u64,b:bool,c:u64,d:bool,e:u64,f:bool,g:u64";
  const arms = [], calls = [], expected = [];
  const cases = [
    ...tags.map(i => [i, 0, "if first(r,mode)"]),
    ...[...tags].reverse().flatMap(i => [[i, 1, "if mode < 2"], [i, 2, ""]]),
  ];
  for (const [i, mode, guard] of cases) {
    const id = 10 * i + mode;
    arms.push(`Packet.V${i}(r) ${guard} {
      Pick(${id},r.a,r.b,r.c,r.d,r.e,r.f,r.g)
    }`);
    const n = (1n << 64n) - BigInt(10 * i + 1);
    const values = [n, mode !== 2, n - 1n, mode === 1, n - 2n, true, n - 3n];
    calls.push(`show(select(Packet.V${i}(Row(${values})),${mode}));`);
    expected.push(id, n, Number(mode !== 2), n - 1n, Number(mode === 1), n - 2n, 1, n - 3n);
  }
  const source = `
    record Row(${fields});
    record Pick(id:u64,${fields});
    enum Packet { ${tags.map(i => `V${i}(Row)`)} }
    fn select(p:Packet,mode:u64)->Pick {
      ${Array.from({ length: 5 }, (_, i) => `let copy${i}=p;`).join("")}
      match copy4 { ${arms.join("")} }
    }
    fn first(r:Row,mode:u64)->bool { r.b && !r.d && r.f && r.a > r.g && mode == 0 }
    fn show(p:Pick)->unit needs{stdout} {
      print(p.id); print(p.a); print(if p.b {1} else {0});
      print(p.c); print(if p.d {1} else {0}); print(p.e);
      print(if p.f {1} else {0}); print(p.g)
    }
    fn main()->unit needs{stdout}{${calls.join("")}}`;
  const output = [];
  compile(source, byte => output.push(byte), args).api.main();
  assert.equal(Buffer.from(output).toString(), expected.join("\n") + "\n");
  reject(source.replace("match copy4", "let extra=true; match copy4"), /too many local slots/, args);
}

function interactions(compile, reject, args) {
  // A guard after an unconditional arm exits through that arm's else.
  // The body inherits the result pair and a failed try must skip fallback.
  const source = `
    record Data(n:u64, ready:bool);
    record Other(n:u64, ready:bool);
    enum Input { Data(Data), Empty(bool) }
    fn read(x:Input, r:result<u64,bytes>)->result<Data,bytes> {
      match x {
        Input.Empty(flag) { err("empty") }
        Input.Data(row) if ready(row) {
          let n=try r;
          ok(Data(n,row.ready))
        }
        Input.Data(other) { ok(other) }
      }
    }
    fn ready(d:Data)->bool { d.ready }
    export fn probe(on:bool, fail:bool)->u64 {
      let x=Input.Data(Data(17,on));
      match read(x,if fail {err("bad")} else {ok(42)}) {
        ok(row){row.n}
        err(s){len(s)}
      }
    }`;
  const { api } = compile(source, undefined, args);
  assert.equal(api.probe(1, 0), 42n);
  assert.equal(api.probe(1, 1), 3n);
  assert.equal(api.probe(0, 1), 17n);
  reject(source.replace("d:Data", "d:Other"), /argument type mismatch/, args);
  reject(source.replace("->bool { d.ready", "->bool needs{stdout} { d.ready"), /missing effect/, args);

  const difference = `enum N{Value(u64)}
    export fn diff(x:u64,y:u64)->u64 {
      match N.Value(x) {
        N.Value(n) if n>y { n-1-y }
        N.Value(n) { 0 }
      }
    }`;
  const { diff } = compile(difference, undefined, args).api;
  assert.equal(diff(7n, 2n), 4n);
  assert.equal(diff(2n, 7n), 0n);
  reject(difference.replace("{ 0 }", "{ n-y }"), /possible subtraction underflow/, args);
  for (const arm of [
    "ok(n) if n>0 {n} ok(n){0} err(e){e}",
    "err(e) if e>0 {e} err(e){0} ok(n){n}",
  ]) {
    reject(`export fn f(r:result)->u64{match r{${arm}}}`, /^\{ /, args);
  }

  // Sequential guards must not consume a parser frame or local per arm.
  const many = Array.from({ length: 600 }, (_, i) => `N.V(n) if n==${i}{n}`);
  const { pick } = compile(`enum N{V(u64)}
    export fn pick(x:u64)->u64{match N.V(x){${many.join("")}N.V(n){0}}}`,
    undefined, args).api;
  assert.equal(pick(599n), 599n);
  assert.equal(pick(600n), 0n);
}

export function guardTests(compile, reject, tmp) {
  for (const args of [[], ["--runtime"]]) {
    fixtures(compile, reject, args, tmp);
    interleaved(compile, reject, args);
    interactions(compile, reject, args);
  }
}
