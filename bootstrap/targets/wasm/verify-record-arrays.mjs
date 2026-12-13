import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";

const modes = [[], ["--runtime"]];
const route = "record Route<T>(id:u64,stops:[option<T>;3]);";

// Pass the library and the caller as separate inputs. A failed lookup
// must preserve all index bits even when the route itself came from try.
function routes(compile, compiler, tmp) {
  const library = route + `
    enum Problem { Unavailable(u64), BadIndex(u64) }
    fn load(id:u64)->result<Route<u64>,Problem>{
      if id==0 {err(Problem.Unavailable(18446744073709551615))}
      else {ok(Route(stops:[none,some(0),some(id)],id:id))}
    }
    fn revise(id:u64)->result<Route<u64>,Problem>{
      let r=try load(id);
      let edited=Route(stops:array_with(r.stops,2,some(r.id)),..r);
      ok(edited)
    }
    fn numeric(id:u64)->result<Route<u64>,u64>{
      match revise(id){
        ok(r){ok(r)}
        err(e){match e{Problem.Unavailable(x){err(x)}Problem.BadIndex(x){err(x)}}}
      }
    }`;
  const consumer = `
    export fn read(id:u64,i:u64)->result{
      let input:result<Route<u64>,u64>=numeric(id);
      let r=try input;
      let item=try array_get(r.stops,i);
      match item{some(x){ok(x)}none{err(42)}}
    }
    export fn copy(id:u64,i:u64)->result{
      let r=try numeric(id);
      let a=try array_set(r.stops,i,some(id));
      let s=Route(stops:a,..r);
      match r.stops[0]{
        some(x){err(99)}
        none{match s.stops[0]{some(x){ok(x)}none{err(100)}}}
      }
    }`;
  const files = [library, consumer].map((source, i) => {
    const path = join(tmp, `route-${i}.oil`);
    writeFileSync(path, source);
    return path;
  });
  const image = Buffer.from(rebuild(compiler, Buffer.from(library + "\n" + consumer)));
  for (const args of modes) {
    const { bytes, api } = compile("", undefined, [...args, ...files]);
    assert.deepEqual(bytes, image);
    assert.equal(api.read(42n, 2n), 84n);
    const wide = compile("", undefined, [...args, "--wide-results", ...files]).api;
    for (const id of [1n, -(1n << 63n), -1n]) {
      assert.deepEqual(wide.read(id, 0n), [1, 42n]);
      assert.deepEqual(wide.read(id, 1n), [0, 0n]);
      assert.deepEqual(wide.read(id, 2n), [0, id]);
      assert.deepEqual(wide.copy(id, 0n), [0, id]);
      for (const miss of [3n, 4294967297n, -(1n << 63n), -1n]) {
        assert.deepEqual(wide.read(id, miss), [1, miss]);
        assert.deepEqual(wide.copy(id, miss), [1, miss]);
        assert.deepEqual(wide.read(0n, miss), [1, -1n]);
      }
    }
  }
}

function execute(compile, compiler, source, expected) {
  const image = Buffer.from(rebuild(compiler, Buffer.from(source)));
  for (const args of modes) {
    const output = [];
    const { bytes, api } = compile(source, b => output.push(b), args);
    assert.deepEqual(bytes, image);
    api.main();
    assert.equal(Buffer.from(output).toString(), expected);
  }
  return image;
}

// Compare a generic declaration with its concrete equivalent at each
// width. Read every element after an out-of-order construction and copy.
// Pack both result arms at all widths that leave room for the outer tag.
function layouts(compile, compiler, generic) {
  const records = [], functions = [], calls = [], output = [];
  for (let n = 1; n <= 16; n++) {
    const name = "Row" + n;
    const count = Math.min(4, Math.floor(n / 2));
    const tail = n - 2 * count;
    const kind = ["u64", "bool", "bytes"][n % 3];
    const variable = count && generic;
    const type = variable ? `${name}<${kind}>` : name;
    const fields = [], args = [], checks = [], expected = [];
    if (count) {
      fields.push(`items:[option<${variable ? "T" : kind}>;${count}]`);
      const items = [];
      for (let j = 0; j < count; j++) {
        const value = kind === "bool" ? (j ? "true" : "false") :
          kind === "bytes" ? (j ? `"v${j}"` : '""') : (j ? "18446744073709551615" : "0");
        items.push(j === 1 ? "none" : `some(${value})`);
        const show = kind === "bool" ? "if v{1}else{0}" : "v";
        checks.push(`match x.items[${j}]{some(v){print(${show})}none{print("-")}};`);
        expected.push(j === 1 ? "-" : kind === "bool" ? Number(j > 0) : kind === "bytes" ? value.slice(1, -1) : value);
      }
      args.push(`items:[${items}]`);
    }
    if (tail) {
      fields.push(`tail:[u64;${tail}]`);
      const words = Array.from({ length: tail }, (_, j) => 100 * n + j);
      args.unshift(`tail:[${words}]`);
      words.forEach((v, j) => {
        checks.push(`print(x.tail[${j}]);`);
        expected.push(v);
      });
    }
    records.push(`record ${name}${variable ? "<T>" : ""}(${fields});`);
    functions.push(`fn show${n}(x:${type})->unit needs{stdout}{${checks.join("")}}`);
    const row = `${name}(${args})`;
    const copy = tail ? `${name}(tail:x.tail,..x)` : `${name}(items:x.items,..x)`;
    const full = n === 16 ? "let a=x;let b=a;let c=b;" : "";
    functions.push(`fn copy${n}(x:${type})->${type}{${full}if true{${copy}}else{x}}`);
    calls.push(`show${n}(copy${n}(${row}));`);
    output.push(...expected);
    if (n === 16) continue;
    functions.push(`
      fn pass${n}(r:result<${type},u64>)->result<${type},u64>{
        let x=try r;ok(copy${n}(x))
      }
      fn fail${n}(r:result<bool,${type}>)->result<u64,${type}>{
        let x=try r;ok(0)
      }`);
    calls.push(`
      match pass${n}(ok(${row})){ok(a){show${n}(a)}err(e){print("bad")}};
      match fail${n}(err(${row})){err(b){show${n}(b)}ok(v){print("bad")}};`);
    output.push(...expected, ...expected);
  }
  const source = [...records, ...functions, "fn main()->unit needs{stdout}{", ...calls, "}"].join("\n");
  return execute(compile, compiler, source, output.join("\n") + "\n");
}

function context(compile, compiler) {
  const source = route + `
    record Quad<A,B,C,D>(a:A,b:B,c:C,d:[option<D>;2]);
    fn mark(s:bytes)->bytes needs{stdout}{write(s);s}
    fn base()->Route<bytes> needs{stdout}{write("B");Route(3,[none,none,none])}
    fn choose(b:bool)->result<Route<bytes>,Route<bool>>{
      let r:result<Route<bytes>,Route<bool>>=if b{ok(Route(1,[none,none,none]))}
        else{err(Route(2,[none,some(false),none]))};
      r
    }
    fn feed(b:bool)->result<Quad<bool,u64,bytes,bool>,Quad<bytes,bool,u64,bytes>>{
      let r:result<Quad<bool,u64,bytes,bool>,Quad<bytes,bool,u64,bytes>>=
        if b{ok(Quad(true,42,"ok",[none,some(false)]))}
        else{err(Quad("err",false,10,[none,some("E")]))};
      r
    }
    fn main()->unit needs{stdout}{
      let old=Route(42,if true{[none,none,none]}else{[none,some("ok"),none]});
      let a=Route(stops:array_with([none,none,none],2,some("A")),..old);
      let b=Route(stops:[some(mark("X")),none,some(mark("Y"))],id:2,..base());
      match Route(stops:[none,none,none],..b).stops[2]{some(x){write(x)}none{write("-")}};
      match a.stops[2]{some(x){write(x)}none{write("-")}};
      for i in range(2){
        match choose(i==0){
          ok(row){match row.stops[0]{none{write("N")}some(x){write(x)}}}
          err(row){match row.stops[1]{none{write("-")}some(x){write(if x{"T"}else{"F"})}}}
        };
        match feed(i==0){
          ok(row){if row.a{write(row.c)}}
          err(row){match row.d[1]{none{write("-")}some(x){write(x)}}}
        }
      }
    }`;
  execute(compile, compiler, source, "XYB-ANokFE");
}

function failures(reject, compiler) {
  const pair = "result<Route<u64>,Route<bytes>>";
  const wide = "record Big(x:[u64;8],y:[option<bool>;4]);";
  for (const [body, message] of [
    ["record Loop(@next:Loop);", "recursive record layout"],
    ["record Loop<T>(v:T,@next:[option<Loop<T>>;1]);", "recursive record layout"],
    ["record Big(x:[u64;8],y:[option<bool>;4],@z:u64);", "too many record words"],
    [wide + "fn f(x:result<@Big,u64>)->unit{}", "invalid result payload type"],
    [wide + "fn f(x:result<u64,@Big>)->unit{}", "invalid result payload type"],
    [wide + "fn f(x:Big,y:bool)->unit@{}", "too many argument slots"],
    [wide + "fn f(x:Big)->unit{let a=x;let b=a;let c=b;let @d=c;}", "too many local slots (limit 64)"],
    ["record R(a:[option<@slice>;1]);", "invalid option payload type"],
    ["record R<T>(a:[@T;1]);", "array element type must be u64"],
    ["record R(a:[option<bool>;@5]);", "option array length must be 1..4"],
    ["fn f()->unit{let r=@Route(1,[none,none,none]);}", "cannot infer option payload"],
    ["fn f()->unit{let r=Route(1,@[some(0)]);}", "record field type mismatch"],
    ["fn f()->unit{let r=Route(1,@[1,2,3]);}", "record field type mismatch"],
    ["fn f()->unit{let r=Route(1,[none,some(0),@some(false)]);}", "mixed array element types"],
    ["fn f(r:Route<u64>)->unit{let v=r.stops[@3];}", "array index out of bounds"],
    ["fn f(r:Route<u64>)->unit{r.stops[1]@=none;}", "arrays are immutable"],
    ["fn f(r:Route<bool>)->unit{let u=Route(stops:[some(0),none,none],..@r);}", "record update base type mismatch"],
    ["fn f(r:Route<@slice>)->unit{}", "invalid option payload type"],
    ["record Box<T>(v:T);fn f(r:result<@Box<slice>,u64>)->unit{}", "invalid result payload type"],
    ["fn f(r:result<@Route,u64>)->unit{}", "invalid result payload type"],
    [`fn f()->${pair}{@ok(Route(1,[some(false),none,none]))}`, "result payload type mismatch"],
    [`fn f()->${pair}{@err(Route(1,[some(false),none,none]))}`, "result payload type mismatch"],
    [`fn f(x:${pair})->result<u64,Route<bool>>{let r=@try x;ok(r.id)}`, "try error type mismatch"],
    [`fn f(x:${pair})->unit{}fn g(y:result<Route<bool>,Route<bytes>>)->unit{f(@y)}`, "result argument mismatch"],
    [`export fn f(r:@${pair})->unit{}`, "cannot export typed result: host ABI requires result<u64, u64>"],
  ]) {
    const marked = route + body + "fn main()->unit{}";
    const source = marked.replace("@", "");
    const offset = marked.indexOf("@");
    const error = `${message} ${offset}`;
    for (const args of modes) reject(source, error + "\n", args);
    assert.throws(() => rebuild(compiler, Buffer.from(source)),
      e => e instanceof SyntaxError && e.message === error && e.offset === offset);
  }
}

export function recordArrayTests(compile, reject, compiler, tmp) {
  routes(compile, compiler, tmp);
  context(compile, compiler);
  assert.deepEqual(layouts(compile, compiler, true), layouts(compile, compiler, false));
  failures(reject, compiler);
}
