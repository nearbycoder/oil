import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

function fixtures(compile, reject, args) {
  const trace = [];
  const { api } = compile("", b => trace.push(b), [...args, "../../../examples/variants.oil"]);
  api.main();
  assert.equal(Buffer.from(trace).toString(), "true\nfalse\n");
  assert.equal(api.channel_high(0n, 1n), 1);
  assert.equal(api.channel_high(1n, 511n), 0);
  assert.equal(api.channel_high(1n, -1n), 1);

  for (const name of [
    "variants/pass/typed", "variants/pass/mixed", "variants/pass/wide",
    "labeled/pass/events", "typed/pass/decoder", "typed/pass/readings",
    "typed/pass/blocks", "typed/pass/switches", "typed/pass/wide",
    "typed/pass/recovery", "typed-effects/lookup", "typed-effects/records",
  ]) {
    const path = "../../tests/" + name;
    const paths = [...args, path + ".oil"];
    // Three native fixtures have a dynamic count. Also run them in
    // standalone mode with a bound covering the actual callers.
    const dynamic = ["variants/pass/mixed", "variants/pass/wide", "typed/pass/blocks"].includes(name);
    const bounded = dynamic && !args.includes("--runtime");
    if (bounded) reject("", /range must be bounded/, paths);
    const source = bounded ? readFileSync(path + ".oil", "utf8")
      .replace(/\b(n|count): u64\)/, "$1: u64[0..=5])") : "";
    const output = [];
    compile(source, b => output.push(b), bounded ? args : paths).api.main();
    assert.deepEqual(Buffer.from(output), readFileSync(path + ".out"), name);
  }

  // The native argument ABI has a smaller word limit. Wasm also has
  // no borrow syntax. Check all remaining shared failures by diagnostic.
  const dir = "../../tests/variants/fail/";
  for (const line of readFileSync(dir + "expected.tsv", "utf8").trim().split("\n")) {
    const [name, message] = line.split("\t");
    if (name === "argument-slots.oil" || name.startsWith("borrow-")) continue;
    const reason = name === "bound.oil" ? "argument outside declared range" : message.split(" (")[0];
    reject("", new RegExp(reason), [...args, dir + name]);
  }
}

// Dispatch in reverse order. The common layout must preserve the high
// bits of every integer, with bool fields before, between and after them.
function widths(compile, args) {
  const records = [], tags = ["Flag(bool)"], arms = [], calls = [], expected = [];
  for (let n = 1; n <= 7; n++) {
    const fields = [], values = [], body = [];
    for (let i = 0; i < n; i++) {
      const bool = i % 3 === 0;
      const value = bool ? (i !== 3) : (1n << 64n) - BigInt(10 * n + i);
      fields.push(`x${i}:${bool ? "bool" : "u64"}`);
      values.push(value);
      body.push(bool ? `print(if p.x${i} {1} else {0})` : `print(p.x${i})`);
      expected.push(String(bool ? Number(value) : value));
    }
    records.push(`record R${n}(${fields});`);
    tags.push(`V${n}(R${n})`);
    arms.unshift(`Packet.V${n}(p){${body.join(";")}}`);
    calls.push(`show(Packet.V${n}(R${n}(${values}),));`);
  }
  const output = [];
  compile(`
    ${records.join("")}
    enum Packet { ${tags}, }
    fn main()->unit needs{stdout}{ ${calls.join("")} show(Packet.Flag(true)) }
    fn show(x:Packet)->unit needs{stdout}{
        match x { ${arms.join("")} Packet.Flag(p){print(if p {"end"} else {"bad"})} }
    }`, b => output.push(b), args).api.main();
  assert.equal(Buffer.from(output).toString(), expected.join("\n") + "\nend\n");
}

// Qualified Hit must avoid a false cycle. The two-dot update base must
// still find the real forward call inside a variant.
function forward(compile, reject, args, tmp) {
  const caller = join(tmp, "enum-caller.oil");
  const schema = join(tmp, "enum-schema.oil");
  const dest = join(tmp, "enum-invalid.wasm");
  const entry = `export fn Hit(n:u64)->u64{
    let enum:Reply=next(Key.Hit(Row(value:n, . // base
                                         . initial())));
    match enum { Reply.Ready(r){if r.ok {r.value} else {0}} }
}`;
  const types = `record Row(ok:bool, value:u64);
enum Key{Hit(Row),Miss(bool)}
enum Reply{Ready(Row)}
record Box(n:u64);
fn next(key:Key)->Reply{
    Reply.Ready(match key {Key.Miss(b){Row(b,0)} Key.Hit(r){Row(ok:!r.ok,..r)}})
}
fn initial()->Row{Row(false,42)}`;
  writeFileSync(caller, entry);
  writeFileSync(schema, types);
  for (const files of [[caller, schema], [schema, caller]]) {
    const { api } = compile("", undefined, [...args, ...files]);
    assert.deepEqual(Object.keys(api), ["Hit"]);
    assert.equal(api.Hit(-1n), -1n);
    assert.equal(api.Hit(42n), 42n);
  }
  writeFileSync(schema, types.replace("Key.Hit(r)", "Reply.Hit(r)"));
  reject("", /^input 2:6:\d+: wrong enum in match /, [...args, "--locations", caller, schema, "-o", dest]);
  assert(!existsSync(dest));
  writeFileSync(caller, "export fn probe()->u64{match Key.Hit(42){Key.Hit(n){n}}}");
  writeFileSync(schema, "enum Key{Hit(u64)}");
  assert.equal(compile("", undefined, [...args, caller, schema]).api.probe(), 42n);
  reject(entry + types, /record must precede functions/, args);
  reject(`record Row(x:u64); enum Key{Hit(Row)}
    fn looped()->Row{match Key.Hit(Row(..looped())){Key.Hit(r){r}}}
    fn main()->unit{}`, /recursive call cycle/, args);
}

// The inferred blocks widen and shrink the success path around the
// same enum error. A failed try must bypass just the rest of its arm.
const results = `
record Row(a:u64,b:bool,c:u64,d:bool);
enum Choice{Left(bool), Right(u64), Other(bytes)}
enum Answer{Row(Row), Empty(bool)}
fn test(c:Choice, r:result<bool,Choice>)->result<Answer,Choice>{
    match c {
        Choice.Right(n){let b=try r; ok(Answer.Row(Row(n,b,42,true)))}
        Choice.Other(s){err(Choice.Other(s))}
        Choice.Left(b){ok(Answer.Empty(b))}
    }
}
fn reduce(r:result<Answer,Choice>)->result<u64,Choice>{
    let a=try r;
    ok(match a {
        Answer.Row(x){if x.b && x.d {x.a} else {x.c}}
        Answer.Empty(b){if b {1} else {0}}
    })
}
export fn probe(n:u64, on:bool, fail:bool)->result{
    let c=Choice.Right(n);
    let r:result<bool,Choice>=if fail {err(c)} else {ok(on)};
    let inferred=if on {
        let b=try r;
        test(c,ok(b))
    } else {test(c,r)};
    match reduce(inferred){
        ok(v){ok(v)}
        err(e){match e {
            Choice.Other(s){err(len(s))}
            Choice.Left(b){err(0)}
            Choice.Right(v){err(v)}
        }}
    }
}`;

function interactions(compile, reject, args) {
  const packed = compile(results, undefined, args).api;
  assert.equal(packed.probe(17n, 1, 0), 34n);
  assert.equal(packed.probe(17n, 0, 1), 35n);
  assert.throws(() => packed.probe(-1n, 1, 1), WebAssembly.RuntimeError);
  const wide = compile(results, undefined, [...args, "--wide-results"]).api;
  for (const flag of [0, 1]) {
    assert.deepEqual(wide.probe(-1n, flag, 0), [0, flag ? -1n : 42n]);
    assert.deepEqual(wide.probe(-1n, flag, 1), [1, -1n]);
  }

  const handlers = `
record Fault(value:u64, retry:bool);
enum Problem{Denied(bytes),Failed(Fault)}
enum Other{Denied(bytes),Failed(Fault)}
fn start(n:u64,x:u64,b:bool)->result<u64,Problem>{
    if b {err(Problem.Failed(Fault(n,b)))} else {ok(n)}
}
fn again(e:Problem,x:u64,b:bool)->result<u64,Problem> needs{stdout}{
    write("R");
    match e {
        Problem.Failed(f){if f.retry && b {ok(wrap_add(f.value,x))} else {err(e)}}
        Problem.Denied(text){err(e)}
    }
}
fn tick(n:u64,x:u64,b:bool)->result<u64,Problem> needs{stdout}{write("T");ok(n)}
fn service()->u64 needs{stdout}{write("A");2}
fn flag(b:bool)->bool needs{stdout}{write("B");b}
fn subject(b:bool)->Problem needs{stdout}{
    write("S");
    let plan=recover(and_then(defer(start,18446744073709551615),tick),again);
    match run(plan,service(),flag(b)){
        ok(n){Problem.Failed(Fault(n,false))}
        err(e){e}
    }
}
fn main()->unit needs{stdout}{
    for i in range(2){
        match subject(i==0){
            Problem.Denied(text){print(text)}
            Problem.Failed(f){print(f.value)}
        }
    }
}`;
  const output = [];
  compile(handlers, b => output.push(b), args).api.main();
  assert.equal(Buffer.from(output).toString(), "SABR1\nSABT18446744073709551615\n");
  reject(handlers.replace(",again);", ",wrong);") +
    "fn wrong(e:Other,x:u64,b:bool)->result<u64,Problem>{ok(0)}", /recovery handler input type mismatch/, args);
  reject(handlers.replace("tick(n:u64,x:u64,b:bool)->result<u64,Problem>",
    "tick(n:u64,x:u64,b:bool)->result<u64,Other>"), /mismatched handler result/, args);
  reject(handlers.replace("tick(n:u64,x:u64,b:bool)", "tick(n:u64,x:u64,b:bytes)"), /mismatched service/, args);
  for (const [services, message] of [
    ["", /missing service/], [",2", /missing second service/],
    [",2,0", /wrong service type/], [",2,true,3", /too many services/],
    [",2,false", /missing effect for run/],
  ]) {
    reject(handlers + `fn bad()->unit{
        let r=run(recover(defer(start,1),again)${services});
    }`, message, args);
  }
}

function invalid(compile, reject, args) {
  const types = "enum C{On(bool),Off(u64)} enum D{On(bool),Off(u64)} ";
  const main = "fn main()->unit{}";
  for (const flags of [args, [...args, "--wide-results"]]) {
    reject(types + "export fn f(c:C)->unit{}", /cannot export enum/, flags);
    reject(types + "export fn f()->C{C.On(true)}", /cannot export enum/, flags);
    reject(types + "export fn f()->result<C,D>{ok(C.On(true))}", /cannot export typed result/, flags);
  }
  for (const [bad, message] of [
    ["enum E{}", /empty enum/],
    ["enum e{On(bool)}", /uppercase enum name/],
    ["enum E{on(bool)}", /variant must start/],
    ["enum E{X(bool),X(u64)}", /duplicate variant/],
    ["enum E{X()}", /invalid variant payload type/],
    ["enum E{X(u64,bool)}", /^\) /],
    ["enum E{A(bool),B(bool),C(bool),D(bool),E(bool),F(bool),G(bool),H(bool),I(bool)}", /too many variants/],
    ["enum C{Other(bool)}", /duplicate enum/],
    ["record C(x:u64);", /duplicate record/],
    ["fn C()->u64{1}", /duplicate function/],
    ["fn f()->unit{} enum E{X(u64)}", /enum must precede functions/],
    ["fn f()->C{C(true)}", /expected qualified variant/],
    ["fn f()->C{C.Bad(true)}", /unknown variant/],
    ["fn f()->C{C.On(1)}", /variant payload type mismatch/],
    ["fn f()->C{C.On(true,false)}", /^\) /],
    ["fn f()->C{D.On(true)}", /return type mismatch/],
    ["fn f(c:C)->unit{let d:D=c;}", /binding type mismatch/],
    ["fn f(c:C)->unit{g(c)} fn g(d:D)->unit{}", /argument type mismatch/],
    ["fn f(c:C)->C{if true{c}else{D.On(true)}}", /branch type mismatch/],
    ["fn f(c:C)->C{fold i in range(1) with x=c{D.On(true)}}", /fold type changed/],
    ["fn f(c:C)->bool{c.On}", /expected record/],
    ["fn f(c:C)->bool{c==c}", /expected u64 operands/],
    ["fn f(c:C)->bool{match c{}}", /missing match arm/],
    ["fn f(c:C)->bool{match c{C.On(x){x}C.On(y){y}}}", /duplicate match arm/],
    ["fn f(c:C)->bool{match c{C.On(x){x}D.Off(y){false}}}", /wrong enum in match/],
    ["fn f(c:C)->bool{match c{C.On(x){x}C.No(y){false}}}", /unknown variant/],
    ["fn f(c:C)->bool{match c{C.On(x){x}C.Off(y){true}C.On(z){z}}}", /too many match arms/],
    ["fn f(c:C)->bool{match c{C.On(x){x}C.Off(y){y}}}", /match branches have different types/],
    ["fn f(c:C)->unit{match c{C.On(c){}C.Off(y){}}}", /duplicate binding/],
    ["fn f()->unit{match C.Off(1){C.Off(n){}C.On(x){print(1)}}}", /missing effect/],
    ["fn f()->C{C.Off(cell(1))}", /missing effect/],
    ["fn f(c:C)->unit{let b=try c;}", /try expects result/],
    ["fn f(n:u64,c:C)->result{ok(n)} fn g()->unit{let p=defer(f,42);}", /expected handler/],
    ["fn f()->unit{let p=defer(C,1);}", /expected handler/],
    ["enum E{A(bool),B(bool),C(bool)} fn f(e:E)->u64{1/match e{E.A(b){1}E.B(b){0}E.C(b){2}}}",
      /possible division by zero/],
  ]) reject(types + bad + main, message, args);

  // Exercise the very last nominal ID on both sides of a result.
  const full = Array.from({ length: 256 }, (_, i) => `enum T${i}{V(u64)}`).join("");
  const probe = `export fn last()->u64{
      let r:result<T255,T255>=err(T255.V(42));
      match r {ok(t){0} err(t){match t{T255.V(n){n}}}}
  }`;
  assert.equal(compile(full + probe, undefined, args).api.last(), 42n);
  reject(full + "record Extra(x:bool);" + probe, /too many records or enums/, args);
}

export function enumTests(compile, reject, tmp) {
  for (const args of [[], ["--runtime"]]) {
    fixtures(compile, reject, args);
    widths(compile, args);
    forward(compile, reject, args, tmp);
    interactions(compile, reject, args);
    invalid(compile, reject, args);
  }
}
