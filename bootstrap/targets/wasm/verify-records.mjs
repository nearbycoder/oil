import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// Run the same Oil sources and expected output as the native record suite.
// The effects fixtures also check that discarded fields run exactly once.
function fixtures(compile, reject, args) {
  for (const name of [
    "abi/mixed", "abi/projections", "abi/wide",
    "basics/branches", "basics/layout",
    "bounds/high_bit", "bounds/nonzero",
    "effects/arguments", "effects/branches",
    "fold/empty", "fold/forward", "fold/rotate",
  ]) {
    const dir = `../../tests/records/positive/${name}`;
    const paths = [...args, `${dir}/main.oil`];
    // Only the rotation fixture has a runtime-sized iteration count.
    if (name === "fold/rotate" && !args.includes("--runtime")) {
      reject("", /range must be bounded/, paths);
      continue;
    }
    const output = [];
    compile("", (b) => output.push(b), paths).api.main();
    assert.deepEqual(Buffer.from(output), readFileSync(`${dir}/stdout`), name);
  }
}

function capacity(compile, reject, args) {
  const declarations = Array.from({ length: 256 }, (_, i) =>
    `record Tag${i}(value:u64);`,
  ).join("\n");
  const use = "export fn last()->u64{Tag255(42).value}";
  assert.equal(compile(declarations + use, undefined, args).api.last(), 42n);
  reject(declarations + "record Extra(v:bool);" + use, /too many records/, args);

  // At 64 parameter slots, one bit per slot leaves no space for the
  // return type. Distinguish both the first parameter and the result.
  const tail = "b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64";
  const params = Array.from("bcdefgh", (x) => `${x}:Words`).join(",");
  const rest = ",Words(1,2,3,4,5,6,7,8)".repeat(7);
  const full = `
record Words(a:u64,${tail});
record Flags(a:bool,${tail});
fn first(a:Words,${params})->u64{a.a}
fn last(a:Flags,${params})->u64{h.h}
fn flag(a:Flags,${params})->bool{a.a}
export fn probe()->u64 {
    let w=Words(34,0,0,0,0,0,0,0);
    let f=Flags(true,0,0,0,0,0,0,0);
    if flag(f${rest}) {wrap_add(first(w${rest}),last(f${rest}))} else {0}
}`;
  assert.equal(compile(full, undefined, args).api.probe(), 42n);
  reject(full + `fn extra(a:Words,${params},x:bool)->unit{}`, /too many local slots/, args);
}

export function recordTests(compile, reject) {
  for (const args of [[], ["--runtime"]]) {
    fixtures(compile, reject, args);
    capacity(compile, reject, args);

    // These guards prove the bounds used by the frames example. "record"
    // remains a valid local name, as in existing Wasm applications.
    const checked = compile(`
record Header(channel:u64[1..=15], size:u64[0..=255]);
export fn check(channel:u64, size:u64)->u64 {
    if channel == 0 {0} else {
        if channel > 15 {0} else {
            if size > 255 {0} else {
                let record = Header(channel, size);
                record.size / record.channel
            }
        }
    }
}`, undefined, args).api;
    assert.equal(checked.check(15n, 255n), 17n);
    assert.equal(checked.check(0n, 3n), 0n);
    assert.equal(checked.check(16n, 32n), 0n);
    assert.equal(checked.check(1n, 256n), 0n);

    // Entry and result share a Wasm layout. The private signature mixes
    // both with a restricted scalar positioned after two records.
    const source = `
record Header(channel: u64[1..=15], size: u64[0..=255]);
record Entry(ready:bool, value:u64);
export fn dispatch(r:result, keep:bool)->result {
    let p:Entry=pick(Header(3,120),r,Header(15,255),keep,2);
    if p.ready {ok(p.value)} else {err(p.value)}
}
fn pick(a:Header, r:result, b:Header, keep:bool, n:u64[1..=2],)->Entry {
    let h=if keep {a} else {b};
    let scale=h.size/h.channel+n;
    match r {
        ok(v){Entry(true,wrap_add(scale,v))}
        err(e){Entry(false,e)}
    }
}`;
    const { api } = compile(source, undefined, args);
    assert.deepEqual(Object.keys(api), ["dispatch"]);
    assert.equal(api.dispatch(0n, 1), 84n);
    assert.equal(api.dispatch(2n, 0), 40n);
    assert.equal(api.dispatch(85n, 0), 85n);
    const wide = [...args, "--wide-results"];
    const { dispatch } = compile(source, undefined, wide).api;
    assert.deepEqual(dispatch(0, 0n, 1), [0, 42n]);
    assert.deepEqual(dispatch(1, -1n, 0), [1, -1n]);
    reject(source.replace("keep,2", "keep,3"), /argument outside declared range/, args);
    reject(source.replace("ok(p.value)", "ok(p)"), /argument type mismatch/, args);
    reject(source.replace("match r", "match Entry(true,1)"), /expected result/, args);

    const types = "record A(v:u64[1..=8]);record B(v:u64[1..=8]);";
    for (const flags of [args, wide]) {
      reject(types + "export fn f(x:A)->u64{x.v}", /cannot export record/, flags);
      reject(types + "export fn f()->A{A(1)}", /cannot export record/, flags);
    }
    for (const [bad, message] of [
      ["record A(x:bool);", /duplicate record/],
      ["record small(x:u64);", /expected uppercase record name/],
      ["record C();", /empty record/],
      ["record C(x:u64,x:bool);", /duplicate field/],
      ["record C(x:u64)", /;/],
      ["record C(x:u64[8..=1]);", /empty integer range/],
      ["record C(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64,i:u64);", /too many record fields/],
      ["fn A()->bool{true}", /duplicate function/],
      ["fn f(x:Unknown)->unit{}", /unknown type/],
      ["fn f()->A{A()}", /wrong argument count/],
      ["fn f()->A{A(1,2)}", /wrong argument count/],
      ["fn f()->A{A(true)}", /argument type mismatch/],
      ["fn f()->A{A(0)}", /argument outside declared range/],
      ["fn f()->A{A(9)}", /argument outside declared range/],
      ["fn f(x:u64)->A{A(x)}", /argument outside declared range/],
      ["fn f(a:A)->u64[1..=7]{a.v}", /return outside declared range/],
      ["fn f(a:A)->u64{a.x}", /unknown field/],
      ["fn f(a:A)->unit{a.v=2;}", /record fields are immutable/],
      ["fn f(a:u64)->u64{a.v}", /expected record/],
      ["fn f(a:A)->u64{a}", /return type mismatch/],
      ["fn f()->A{B(1)}", /return type mismatch/],
      ["fn f()->unit{let a:A=B(1);}", /binding type mismatch/],
      ["fn f(a:A)->A{a} fn g()->A{f(B(1))}", /argument type mismatch/],
      ["fn f(a:A)->A{a} fn g()->A{f(1)}", /argument type mismatch/],
      ["fn f()->A{if true{A(1)}else{B(1)}}", /branch type mismatch/],
      ["fn f()->A{fold i in range(1) with x=A(1){B(1)}}", /fold type changed/],
      ["fn f(a:A)->bool{a==a}", /expected u64 operands/],
      ["fn f(n:u64,s:A)->result{ok(n)} fn g()->result{run(defer(f,1),A(1))}", /expected handler/],
    ]) reject(types + bad + "fn main()->unit{}", message, args);
    for (const type of ["A", "bytes", "slice", "result", "unit"]) {
      reject(types + `record C(x:${type});fn main()->unit{}`, /expected scalar field/, args);
    }
  }
}
