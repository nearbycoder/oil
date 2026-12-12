import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

// Send both tags of each pair through a forward call, a fold and try.
// Include identical payloads with opposite tags and a false boolean.
function allPairs() {
  const payloads = [
    ["u64", "18446744073709551615", "v", "18446744073709551615"],
    ["bool", "false", "if v {1} else {0}", "0"],
    ["bytes", '"message"', "v", "message"],
    ["slice", "packed_slice(33554425,7)", "slice_len(v)", "7"],
  ];
  let calls = "", helpers = "", expected = "";
  for (const success of payloads) {
    for (const error of payloads) {
      const name = `pass_${success[0]}_${error[0]}`;
      const pair = `result<${success[0]},${error[0]}>`;
      helpers += `
        fn ${name}(input:${pair})->${pair} {
            fold i in range(2) with state=input {
                let payload=try state;
                ok(payload)
            }
        }`;
      for (const [tag, payload] of [["ok", success], ["err", error]]) {
        calls += `
          match ${name}((${tag}(${payload[1]}))) {
              err(v){write("err "); print(${error[2]})}
              ok(v){write("ok "); print(${success[2]})}
          };`;
        expected += `${tag} ${payload[3]}\n`;
      }
    }
  }
  return [`fn main()->unit needs{stdout}{${calls}} ${helpers}`, expected];
}

// The match input defaults to a numeric result. Its arms inherit the
// annotated pair. The inferred fold body gets its context from start.
// Each try calls trace exactly once, even after the first failure.
const blocks = `
fn trace(i:u64,r:result<bool,bytes>)->result<bool,bytes> needs{stdout}{
    write(i); r
}
fn scan(count:u64[0..=4])->unit needs{stdout}{
    let start:result<bool,bytes>=match ok(1){
        err(code){err("unexpected")}
        ok(n){fold j in range(n) with acc=(ok(false)) {
            let bit=try acc;
            if bit {ok(false)} else {(ok(true))}
        }}
    };
    let final=fold i in range(count) with state=start {
        let flag=try trace(i,state);
        write(".");
        if i==1 {err("stop")} else {ok(!flag)}
    };
    match final {
        ok(flag){print(if flag {"on"} else {"off"})}
        err(message){print(message)}
    }
}
fn main()->unit needs{stdout}{scan(0); scan(1); scan(4)}
`;

// A failed try leaves just the match arm. The slice remains a live view
// after propagation, including when the success payload is a bool.
const views = `
fn select(r:result<bool,slice>)->result<bytes,slice> needs{stdout}{
    let text:result<bytes,slice>=match ok(1){
        ok(n){let active=try r; ok(if active {"on"} else {"off"})}
        err(code){ok("unused")}
    };
    write("selected ");
    text
}
fn last()->result<u64,bool>{
    let input:result<u64,bool>=ok(18446744073709551614);
    let n=try input;
    ok(n+1)
}
fn main()->unit needs{native,stdout}{
    let failed=select(err(packed_slice(33554431,1)));
    let stored=packed_set(33554431,255);
    match failed {
        err(view){match slice_get(view,0){ok(n){print(n)} err(e){print(e)}}}
        ok(text){print(text)}
    };
    match last(){ok(n){print(n)} err(b){print(0)}}
}
`;

// A bool success needs just one reusable i64 temporary for a possible
// wide error. The parameter and 61 live i32 bindings fill the other slots.
function boolSlots(compile, reject, args) {
  const chain = n => `
    fn check(r:result<bool,u64>)->result {
        ${Array.from({length:n}, (_, i) => `let b${i}=try r;`).join("")}
        ok(if b0 && b${n - 1} {1} else {0})
    }
    export fn probe(failed:bool)->result {
        check(if failed {err(9223372036854775808)} else {ok(true)})
    }`;
  const flags = [...args, "--wide-results"];
  const { api } = compile(chain(61), undefined, flags);
  assert.deepEqual(api.probe(0), [0, 1n]);
  assert.deepEqual(api.probe(-7), [1, -(1n << 63n)]);
  reject(chain(62), /too many local slots/, flags);
}

// Use the native checker's rejection cases, including equal-layout payloads.
function sharedFailures(reject, args, tmp) {
  const dir = "../../tests/typed/fail";
  const messages = new Map(readFileSync(join(dir, "expected.tsv"), "utf8")
    .trim().split("\n").map(line => line.split("\t")));
  const dest = join(tmp, "rejected-typed.wasm");
  for (const name of [
    "argument-payload", "argument", "binding", "branches", "err-payload", "fold",
    "hidden-error", "legacy-payload", "match-branches", "match-duplicate", "match-missing", "nested",
    "nominal-error", "try-nominal", "wide",
    "ok-payload", "range", "return", "try-block", "try-inferred", "try-legacy",
    "try-multiple", "try-range", "try-success", "unit",
  ]) {
    const file = name + ".oil";
    const expected = messages.get(file);
    assert(expected, file);
    const path = join(dir, file);
    // A bad propagated error must point to the offending try, even if
    // the block's actual return type becomes known only at the end.
    const at = expected === "try error type mismatch"
      ? " " + readFileSync(path).indexOf("try ") + "\\n$" : "";
    reject("", new RegExp(expected + at), [...args, path, "-o", dest]);
    assert(!existsSync(dest));
  }
}

function typedFailures(reject, args) {
  for (const flags of [args, [...args, "--wide-results"]]) {
    for (const type of ["result<bool,u64>", "result<u64,bytes>", "result<slice,bool>"]) {
      const reason = /cannot export typed result.*result<u64, u64>/;
      reject(`export fn foo(x:${type})->unit{}`, reason, flags);
      reject(`export fn foo()->${type}{ok(1)}`, reason, flags);
    }
  }
  for (const [source, reason] of [
    ["fn f()->result<bool,bytes>{ok(1)}", /result payload type mismatch/],
    ["fn accept(x:result<bool,u64>)->unit{}" +
     "fn f()->unit{let x:result<bool,bytes>=ok(true);accept(x)}", /result argument mismatch/],
    ["fn f(x:result<slice,bytes>)->result<u64,bool>{let s=try x;ok(slice_len(s))}", /try error type mismatch/],
    ["fn f(x:result<bool,bytes>)->unit{g(x)} fn g(x:result<slice,bytes>)->unit{}", /result argument mismatch/],
    ["fn f(x:result<bool,bytes>)->unit{g(x)} fn g(x:result)->unit{}", /result argument mismatch/],
    ["fn f()->result<bool,bytes>{let v=ok(true);v}", /result requires a u64 payload/],
    ["fn f()->result<bool,bytes>{match ok(true){ok(n){ok(true)} err(e){ok(false)}}}", /result requires a u64 payload/],
    ["fn f(x:result<bool,bytes>)->result<bool,bytes>{let a=try x;print(1);ok(a)}", /missing effect/],
    ["fn f(x:result<bool,bytes>)->unit{match x{err(e){} err(e){}}}", /duplicate match arm/],
    ["fn f(x:result<bool,bytes>)->unit{match x{err(e){} ok(v){} err(e){}}}", /duplicate match arm/],
    ["fn f(x:result<bool,bytes>)->unit{match x{err(e){} ok(v){let copy=e;}}}", /unknown binding/],
    ["fn try(r:result<bool,bytes>)->result<bool,bytes>{let x:result<bool,bytes>=try (r);x}", /try binding cannot have a type annotation/],
    ["fn f(x:result<bool,u64>)->unit{let a:result<bool,bytes>=x;}", /binding type mismatch/],
    ["fn f()->result<bool,bytes>{ok(true)} fn g()->result<bool,u64>{f()}", /return type mismatch/],
    ["fn f()->result<u64,bytes>{ok(2)} fn g()->result<u64,bytes>{let n=try f();ok(4/n)}", /possible division by zero/],
    ["fn f()->result<u64,bytes>{fold i in range(2) with s=ok(2){let n=try s;ok(n+1)}}", /possible addition overflow/],
    ["fn f(x:slice)->result<bool,bytes> needs{native}{let n=try slice_get(x,0);ok(n==1)}", /try error type mismatch/],
    ["fn h(x:u64,s:bool)->result<bool,u64>{ok(s)} fn f()->unit{let p=defer(h,1);}", /expected handler/],
    ["fn h(x:u64,s:result<bool,bytes>)->result{ok(x)} fn f()->unit{let p=defer(h,1);}", /expected handler/],
    ["record One(n:u64); fn f(x:result<bool,One>)->unit{} fn g()->unit{f(err(1))}", /result payload type mismatch/],
    ["fn f(x:result<bytes,u64[0..=1]>)->unit{}", /invalid result payload type/],
    ["fn f(x:result<bytes>)->unit{}", /expected comma/],
    ["fn f(x:result<bytes,bool,u64>)->unit{}", /expected >/],
  ]) reject(source + " fn main()->unit{}", reason, args);
}

export function typedTests(compile, reject, tmp) {
  const portable = readFileSync(join(tmp, "typed"), "utf8");
  assert.equal(portable, "41\n42\nmissing flag\nempty\n");
  const cases = [
    [readFileSync("../../tests/portable/typed.oil"), portable],
    [readFileSync("../windows/typed-results.oil"),
      "on\noff\ninvalid flag\ntruncated frame\nmissing flag\nmissing length\n"],
    [readFileSync("../../tests/typed/pass/full-width.oil"),
      readFileSync("../../tests/typed/pass/full-width.out", "utf8")],
    allPairs(),
    [blocks, "on\n0.off\n0.1.23stop\n"],
    [views, "selected 255\n18446744073709551615\n"],
  ];
  for (const args of [[], ["--runtime"]]) {
    for (const [source, expected] of cases) {
      const output = [];
      compile(source, b => output.push(b), args).api.main();
      assert.equal(Buffer.from(output).toString(), expected);
    }

    const numeric = `
      fn legacy(r:result)->result{r}
      export fn pass(r:result<u64,u64>)->result<u64,u64>{legacy(r)}
    `;
    const packed = compile(numeric, undefined, args).api;
    const wide = compile(numeric, undefined, [...args, "--wide-results"]).api;
    for (const tag of [0, 1]) {
      const word = BigInt(tag) - 2n;
      assert.equal(packed.pass(word), word);
      assert.deepEqual(wide.pass(tag * 7, -1n), [tag, -1n]);
    }
    boolSlots(compile, reject, args);
    sharedFailures(reject, args, tmp);
    typedFailures(reject, args);
  }

  // The runtime snapshot must survive both a bool try and a later write
  // to the source cells. The default mode still rejects the runtime call.
  const snapshot = `
    fn forward(r:result<bool,bytes>)->result<u64,bytes>{
        let on=try r;
        ok(if on {1} else {0})
    }
    fn main()->unit needs{native,stdout}{
        let a=put_cell(8,65);
        let r=forward(err(bytes_from_cells(8,1)));
        let b=put_cell(8,66);
        match r {err(text){print(text)} ok(n){print(n)}}
    }`;
  reject(snapshot, /requires --runtime/);
  const output = [];
  compile(snapshot, b => output.push(b), ["--runtime"]).api.main();
  assert.deepEqual(output, [65, 10]);
}
