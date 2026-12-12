import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { runInNewContext } from "node:vm";

function shared(compile, reject, args, tmp) {
  const root = "../../tests/option";
  for (const name of ["evaluation", "find", "mixed", "parcel"]) {
    const base = join(root, "pass", name);
    const out = [];
    compile("", b => out.push(b), [...args, base + ".oil"]).api.main();
    assert.deepEqual(Buffer.from(out), readFileSync(base + ".out"), name);
  }

  // Borrowed and generic parameters fail at the signature in Wasm.
  // Exports and slot limits have target-specific diagnostics.
  const diagnostics = new Map([
    ["borrow.oil", /^: /],
    ["generic.oil", /^generic functions are unsupported /],
    ["type-variable.oil", /^generic functions are unsupported /],
    ["export.oil", /cannot export option/],
    ["slots.oil", /too many local slots/],
  ]);
  const dest = join(tmp, "rejected-option.wasm");
  const failures = join(root, "fail");
  for (const line of readFileSync(join(failures, "expected.tsv"), "utf8").trim().split("\n")) {
    const [name, message] = line.split("\t");
    const reason = diagnostics.get(name) ?? new RegExp("^" + message + " ");
    const path = join(failures, name);
    // Older native fixtures reject even the now-supported u64 error.
    if (name === "nested-result.oil") {
      const source = readFileSync(path, "utf8");
      if (source.includes("result<option<bool>, u64>")) {
        compile(source, undefined, args).api.main();
        reject(source.replace(">, u64>", ">, bool>"), reason, [...args, "-o", dest]);
        assert(!existsSync(dest));
        continue;
      }
    }
    reject("", reason, [...args, path, "-o", dest]);
    assert(!existsSync(dest));
  }
}

// Both tagged layouts use a separate i32 tag and a full i64 word.
// In particular none must initialize its inactive payload to zero.
function layouts(compile, reject, args) {
  for (const [type, value] of [["u64", "18446744073709551615"], ["bool", "false"], ["bytes", '""']]) {
    const option = `
      fn make(x:${type}, b:bool)->option<${type}>{if b {some(x)} else {none}}
      fn relay(v:option<${type}>)->option<${type}>{v}
      fn main()->unit{let x=relay(make(${value},true));let y=relay(make(${value},false));}`;
    const result = option.replaceAll(`option<${type}>`, `result<${type},u64>`)
      .replace("some(x)", "ok(x)").replace("none", "err(0)");
    assert.deepEqual(compile(option, undefined, args).bytes, compile(result, undefined, args).bytes);
  }

  // Sixteen parameters and sixteen copies use all 64 slots. Forward
  // the last pair through a call, including its high bit when present.
  const names = Array.from({ length: 16 }, (_, i) => "v" + i);
  const params = names.map(v => v + ":option<u64>").join(",");
  const copies = names.map(v => `let c${v}=${v};`).join("");
  const full = `
    fn last(${params})->option<u64>{${copies}cv15}
    export fn probe(n:u64,present:bool)->u64{
        let some=n;
        let none=last(${"none,".repeat(15)}if present {some(some)} else {(none)});
        match none {none {42} some(x){x}}
    }`;
  const { api } = compile(full, undefined, args);
  for (const n of [0n, 1n, (1n << 63n) - 1n, 1n << 63n, (1n << 64n) - 1n]) {
    assert.equal(api.probe(n, 1), BigInt.asIntN(64, n));
    assert.equal(api.probe(n, 0), 42n);
  }
  reject(full.replace("cv15}", "let extra=0;cv15}"), /too many local slots/, args);
}

// The match subject has its own type. The result arms inherit the
// annotation, and the inferred fold body inherits its accumulator type.
const flow = `
fn cycle(n:u64,count:u64)->option<u64>{
    let start:option<u64>=match ok(n){ok(x){some(x)} err(e){(none)}};
    let run=fold i in range(count&7) with state=start {
        match state {some(x){none} none{some(n)}}
    };
    run
}
export fn convert(n:u64,count:u64)->result{
    match cycle(n,count){none{err(0)} some(x){ok(x)}}
}
fn main()->unit needs{stdout}{
    for i in range(8){
        match cycle(i,i){
            none {continue}
            some(x) {if x==6 {break}; write(x)}
        };
        write(".")
    }
}`;

function interactions(compile, args) {
  const output = [];
  const { api } = compile(flow, b => output.push(b), [...args, "--wide-results"]);
  runInNewContext("main()", { main: api.main }, { timeout: 15000 });
  assert.equal(Buffer.from(output).toString(), "0.2.4.");
  for (const n of [0n, -(1n << 63n), -1n]) {
    for (let count = 0n; count < 8n; count++) {
      assert.deepEqual(api.convert(n, count), count % 2n ? [1, 0n] : [0, n]);
    }
  }
}

function invalid(reject, args) {
  for (const flags of [args, [...args, "--wide-results"]]) {
    reject("export fn f(x:option<bool>)->unit{}", /cannot export option/, flags);
    reject("export fn f()->option<bytes>{none}", /cannot export option/, flags);
  }
  for (const [source, reason] of [
    ["fn some()->unit{}", /reserved function name/],
    ["fn none()->unit{}", /reserved function name/],
    ["fn f()->option<bool>{some()}", /wrong argument count/],
    ["fn f()->option<bool>{some(true,)}", /wrong argument count/],
    ["fn f()->option<bool>{some(true,false)}", /wrong argument count/],
    ["fn f()->option<bool>{let a=if true {some(false)} else {none}; a}", /cannot infer option payload/],
    ["fn f()->option<bool>{match none{some(x){none} none{none}}}", /cannot infer option payload/],
    ["fn f()->option<bool>{some(none)}", /cannot infer option payload/],
    ["fn f()->option<bool>{some(some(true))}", /invalid option payload type/],
    ["fn f(x:slice)->unit{let a=some(x);}", /invalid option payload type/],
    ["fn f()->unit{let a=some(main());}", /invalid option payload type/],
    ["enum E{A(u64)} fn f()->unit{let a=some(E.A(1));}", /invalid option payload type/],
    ["enum E{A(option<u64>)}", /invalid variant payload type/],
    ["record R(a:option<i64>);", /invalid option payload type/],
    ["fn f(x:option<u64>)->result{x}", /return type mismatch/],
    ["fn f(x:result)->option<u64>{x}", /return type mismatch/],
    ["fn f(x:option<bytes>)->option<u64>{x}", /return type mismatch/],
    ["fn f(x:option<u64>)->bool{x==x}", /expected u64 operands/],
    ["fn f(x:option<u64>)->unit{let v=if true{x}else{ok(0)};}", /branches have different types/],
    ["fn h(x:u64,s:u64)->option<u64>{some(x)} fn f()->unit{let p=defer(h,0);}", /expected handler/],
    ["fn f()->unit{match some(0){some(x){} none{print(1)}}}", /missing effect/],
    ["fn f()->option<u64>{some(2)} fn g()->u64{match f(){some(x){1/x} none{0}}}", /division by zero/],
    ["fn f()->option<u64>{fold i in range(2) with a=some(1){match a{some(x){some(x+1)} none{none}}}}",
      /addition overflow/],
  ]) reject(source + " fn main()->unit{}", reason, args);
}

export function optionTests(compile, reject, tmp) {
  for (const args of [[], ["--runtime"]]) {
    shared(compile, reject, args, tmp);
    layouts(compile, reject, args);
    interactions(compile, args);
    invalid(reject, args);
  }

  // A runtime snapshot keeps its original bytes after source mutation.
  const snapshot = `
    fn read()->option<bytes> needs{native}{some(bytes_from_cells(0,1))}
    fn main()->unit needs{native,stdout}{
        let before=put_cell(0,255);
        let saved=read();
        let after=put_cell(0,0);
        match saved {some(s){write(s)} none{write("missing")}}
    }`;
  reject(snapshot, /requires --runtime/);
  const bytes = [];
  compile(snapshot, b => bytes.push(b), ["--runtime"]).api.main();
  assert.deepEqual(bytes, [255]);
}
