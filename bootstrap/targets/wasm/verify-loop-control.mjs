import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { runInNewContext } from "node:vm";

function output(compile, source, args) {
  const bytes = [];
  const { api } = compile(source, b => bytes.push(b), args);
  // A misplaced back edge can otherwise hang the entire verifier.
  runInNewContext("main()", { main: api.main }, { timeout: 15000 });
  return Buffer.from(bytes);
}

// The same 216 (limit, skip, stop) triples as the native suite. Test
// skip before stop, including when the two indices coincide.
function matrix(compile, args) {
  const visit = "if i==skip {continue}; if i==stop {break}; write(i)";
  const both = args.includes("--runtime");
  const source = `
    fn main()->unit needs{native,stdout}{
      for limit in range(6) { for skip in range(6) { for stop in range(6) {
        for i in range(limit) { ${visit} };
        ${both ? `
          write("/");
          let reset=put_cell(0,0);
          while cell(0)<limit {
            let i=cell(0);
            let next=put_cell(0,wrap_add(i,1));
            ${visit}
          };` : ""}
        print(".")
      } } }
    }`;
  let expected = "";
  for (let limit = 0; limit < 6; limit++) {
    for (let skip = 0; skip < 6; skip++) {
      for (let stop = 0; stop < 6; stop++) {
        let trace = "";
        for (let i = 0; i < limit; i++) {
          if (i === skip) continue;
          if (i === stop) break;
          trace += i;
        }
        expected += (both ? trace + "/" + trace : trace) + ".\n";
      }
    }
  }
  assert.equal(output(compile, source, args).toString(), expected);
}

function failures(reject, args, tmp) {
  const outside = "loop control outside loop";
  const fold = "loop control cannot cross fold";
  const pending = "loop control with pending operands";
  const loop = args.includes("--runtime") ? "while false" : "for i in range(0)";
  const prefix = `record Pair(a:u64,b:u64);
    fn f(x:u64,b:bool)->result{ok(x)}
    fn g(x:u64,b:bool,c:bool)->result{ok(x)}
    fn main()->unit{`;
  for (const key of ["break", "continue"]) {
    for (const [body, reason] of [
      ["@KEY;", outside],
      [`${loop} {}; @KEY`, outside],
      ["for j in range(if true {@KEY; 0} else {1}) {}", outside],
      [`${loop} {let n=@KEY;}`, "unknown binding"],
      [`${loop} {@KEY 1;}`, "unknown binding"],
      [`${loop} {let n=fold j in range(2) with a=0 {@KEY; a};}`, fold],
      [`${loop} {let n=fold j in range(if true {@KEY; 1} else {0}) with a=0 {a};}`, fold],
      [`${loop} {let n=fold j in range(2) with a=if true {@KEY; 0} else {1} {a};}`, fold],
      [`${loop} {let n=1+if false {@KEY; 0} else {1};}`, pending],
      [`${loop} {let n=wrap_add(1,if true {@KEY; 0} else {1});}`, pending],
      [`${loop} {let n=f(1,if true {@KEY; true} else {false});}`, pending],
      [`${loop} {let n=Pair(a:0,..if true {@KEY; Pair(1,2)} else {Pair(3,4)});}`, pending],
      [`${loop} {let r=run(defer(f,1),if true {@KEY; true} else {false});}`, pending],
      [`${loop} {let r=run(defer(g,1),true,if true {@KEY; true} else {false});}`, pending],
      [`${loop} {KEY; @print(1)}`, "missing effect"],
      [`${loop} {KEY; let n=1@/0;}`, "possible division by zero"],
      [`${loop} {KEY; let n:bool=1@;}`, "binding type mismatch"],
    ]) {
      const marked = prefix + body.replace("KEY", key) + "}";
      reject(marked.replace("@", ""), new RegExp(`^${reason} ${marked.indexOf("@")}\\n$`), args);
    }
    // The presence of a binding takes precedence even before a semicolon.
    reject(`fn main()->unit{let ${key}=2; ${loop} {${key};}}`, /unused expression/, args);
  }
  const source = join(tmp, "invalid-loop.oil");
  const dest = join(tmp, "invalid-loop.wasm");
  writeFileSync(source, "fn main()->unit{\n  break\n}");
  reject("", /^input 1:2:3: loop control outside loop 19\n$/, [...args, "--locations", source, "-o", dest]);
  assert(!existsSync(dest));
}

export function loopControlTests(compile, reject, tmp) {
  const expected = readFileSync(join(tmp, "loops"));
  for (const args of [[], ["--runtime"]]) {
    assert.deepEqual(output(compile, "", [...args, "loop-control.oil"]), expected);
    matrix(compile, args);
    failures(reject, args, tmp);

    // Reusing the same slots must not reuse a previous branch target.
    // More than 127 enclosing labels need a multi-byte br immediate.
    const repeated = `for i in range(4) {
      if i==0 {continue}; if i==2 {break}; write(i)
    };`;
    const deep = `fn main()->unit needs{stdout}{
      ${repeated.repeat(80)}
      for i in range(4) {
        ${"if true {".repeat(130)}
          if i==0 {continue}; if i==2 {break}
        ${"}".repeat(130)};
        print(i)
      }
    }`;
    assert.equal(output(compile, deep, args).toString(), "1".repeat(81) + "\n");
  }

  const runtime = ["--runtime"];
  const dir = "../../tests/loop-control";
  for (const name of ["nested", "stack", "effects"]) {
    let source = readFileSync(join(dir, name + ".oil"), "utf8");
    if (name === "effects") {
      // A break never bypasses the Wasm range cap. The native fixture
      // exits at index 2, so using the largest allowed limit preserves it.
      reject(source, /range exceeds runtime limit/, runtime);
      source = source.replace("18446744073709551615", "16777216");
    }
    assert.deepEqual(output(compile, source, runtime), readFileSync(join(dir, name + ".out")));
  }
  const guard = `fn main()->unit needs{stdout}{
    for i in range(5) {
      while if i==0 {continue; false} else {if i==2 {break; false} else {false}} {break};
      print(i)
    }
  }`;
  reject(guard, /while requires --runtime/);
  assert.equal(output(compile, guard, runtime).toString(), "1\n");
  const checked = "export fn probe(n:u64)->unit{for i in range(n){break}}";
  reject(checked, /range must be bounded/);
  const { api } = compile(checked, undefined, runtime);
  api.probe(16777216n);
  assert.throws(() => api.probe(16777217n), WebAssembly.RuntimeError);
}
