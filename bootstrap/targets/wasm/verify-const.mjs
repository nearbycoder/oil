import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

function shared(compile, reject, args, tmp, corpus) {
  for (const { paths, output } of corpus.programs) {
    const bytes = [];
    compile("", b => bytes.push(b), [...args, ...paths]).api.main();
    assert.equal(Buffer.from(bytes).toString(), output, paths.join(" "));
  }
  const image = name => compile("", () => {}, [...args, join(tmp, "const", name + ".oil")]).bytes;
  assert.deepEqual(image("named"), image("plain"));

  // Keep the established Wasm wording for runtime subtraction and
  // record arguments. Generic functions fail at the '<' in Wasm.
  for (const { marked, message } of corpus.rejected) {
    let reason = message;
    if (message === "invalid type parameter") {
      reject(marked.replace("@", ""), `generic functions are unsupported ${marked.indexOf("<")}\n`, args);
      continue;
    }
    if (message === "possible underflow" && marked.split("@")[0].includes("fn ")) {
      reason = "possible subtraction underflow";
    }
    if (message === "field outside declared range") reason = "argument outside declared range";
    const offset = Buffer.byteLength(marked.split("@")[0]);
    reject(marked.replace("@", ""), new RegExp(`^${reason} ${offset}\\n$`), args);
  }
}

function folding(compile, reject, args, corpus) {
  const runtime = args.includes("--runtime");
  const limit = runtime ? 262144 : 65536;
  const tooLarge = `source too large ${limit}\n`;
  for (const { name, paths, literal, output, batches } of corpus.programs) {
    if (name === "flat" || (!runtime && (name.startsWith("graph-") || name === "deep"))) {
      reject("", tooLarge, [...args, ...paths]);
      continue;
    }
    const bytes = [];
    const compare = (source, plain, inputs) => {
      const mod = compile(source, b => bytes.push(b), inputs);
      assert.deepEqual(mod.bytes, compile(plain, () => {}, args).bytes, name);
      mod.api.main();
    };
    if (batches && !runtime) {
      reject("", /^too many functions /, [...args, ...paths]);
      for (const [source, plain] of batches) compare(source, plain, args);
    } else {
      compare("", literal, [...args, ...paths]);
    }
    assert.equal(Buffer.from(bytes).toString(), output, name);
  }

  for (const { path, size, reason, offset } of corpus.rejected) {
    reject("", size > limit ? tooLarge : `${reason} ${offset}\n`, [...args, path]);
  }
  const { source, output } = corpus.flat[limit];
  const bytes = [];
  compile(source, b => bytes.push(b), args).api.main();
  assert.equal(Buffer.from(bytes).toString(), output);
  reject(source + " ", tooLarge, args);
}

function widths(compile, reject, args) {
  for (const bits of [8, 16, 32]) {
    const t = "u" + bits;
    const half = 1n << BigInt(bits - 1);
    const top = 2n * half - 1n;
    const defs = `const HALF:u64=${half};const TOP:u64[HALF..=2*HALF]=2*HALF-1;`;
    const source = `
      record Row(n:${t}[HALF/2*2..=TOP], flag:bool);
      export fn step(x:u64)->${t}[0..=HALF+HALF-1] {
        if HALF<=x {
          if x<=TOP {
            let v:${t}[(TOP+1)/2..=TOP]=x;
            advance(Row(v,true))
          } else { 0 }
        } else { 0 }
      }
      fn advance(r:Row)->${t}[HALF..=TOP] {
        if TOP>r.n { next(r.n) } else { HALF }
      }
      fn next(n:${t}[HALF..=TOP-1])->${t}[HALF+1..=TOP] { n+1 }
    `;
    const { api, bytes } = compile(defs + source, undefined, args);
    const expanded = source.replaceAll("HALF", String(half)).replaceAll("TOP", String(top));
    assert.deepEqual(bytes, compile(expanded, undefined, args).bytes);
    for (const x of [0n, half - 1n, half, top - 1n, top, top + 1n, -1n]) {
      assert.equal(api.step(x), x < half || x > top ? 0n : x === top ? half : x + 1n);
    }

    for (const [marked, reason] of [
      [`const X:@${t}=1;`, "expected u64 constant"],
      [`record R(n:${t}[@TOP+1..=TOP]);`, "integer bound exceeds type"],
      [`fn f()->${t}[0..=@(2*HALF)]{0}`, "integer bound exceeds type"],
      [`fn f(n:${t}[HALF..=@TOP-HALF])->unit{}`, "empty integer range"],
      [`fn f()->unit{let @x:${t}[0..=TOP-1]=TOP;}`, "binding outside declared range"],
      [`fn @f()->${t}[HALF..=TOP]{HALF-1}`, "return outside declared range"],
      [`fn f(x:${t}[HALF..=TOP])->unit{} fn g()->unit{f(@TOP+1)}`, "argument outside declared range"],
    ]) {
      const offset = defs.length + marked.indexOf("@");
      reject(defs + marked.replace("@", ""), new RegExp(`^${reason} ${offset}\\n$`), args);
    }
  }
}

// A guarded arm has its own payload binding. Exercise both operand
// orders, option payloads, jumps inside matches and restoration on exit.
function guards(compile, reject, args) {
  const defs = `
    const ZERO:u64=2-2;
    record Data(value:u64, other:u64);
    const LIMIT:u64=2*3;
    enum Event { Value(Data), Empty(bool) }
    const LAST:u64=LIMIT-1;
    fn small(n:u64[0..=LAST])->u64{n}
  `;
  const source = `
    fn choose(e:Event)->option<u64>{
      match e {
        Event.Value(d) if d.value==ZERO { none }
        Event.Value(d) if LIMIT>d.value { some(small(d.value)) }
        Event.Value(d) { some(LIMIT) }
        Event.Empty(flag) { none }
      }
    }
    fn main()->unit needs{stdout}{
      for i in range(LIMIT+2) {
        match choose(Event.Value(Data(i,ZERO))) {
          none { continue }
          some(n) { if n==LIMIT {break}; print(n) }
        }
      }
    }`;
  const output = [];
  compile(defs + source, b => output.push(b), args).api.main();
  assert.equal(Buffer.from(output).toString(), "1\n2\n3\n4\n5\n");
  reject(defs + source.replace("some(LIMIT)", "some(small(d.value))"), /argument outside declared range/, args);
  for (const body of [
    "if x<LIMIT {let n=small(x);};small(x)",
    "if x<LIMIT || true {small(x)}else{ZERO}",
    "if LIMIT>x+ZERO {small(x)}else{ZERO}",
    "if d.value<LIMIT {small(d.other)}else{ZERO}",
    "if d.value<LIMIT {small(e.value)}else{ZERO}",
    "if d.value<LIMIT {small(Data(value:LIMIT,..d).value)}else{ZERO}",
    "if d.value<LIMIT {let n=small(d.value);};small(d.value)",
    "if d.value<LIMIT {ZERO}else{small(d.value)}",
  ]) reject(defs + `fn f(d:Data,e:Data,x:u64)->u64{${body}}`, /argument outside declared range/, args);

  if (args.includes("--runtime")) {
    const loop = `
      export fn probe(x:u64)->unit {
        let d=Data(x,ZERO);
        while d.value<LIMIT {let n=small(d.value);break};
      `;
    const { api } = compile(defs + loop + "}", undefined, args);
    api.probe(0n);
    api.probe(6n);
    reject(defs + loop + "let n=small(d.value);}", /argument outside declared range/, args);

    const scopes = "../../tests/field-guards/pass/scopes";
    const trace = [];
    compile("", b => trace.push(b), [...args, scopes + ".oil"]).api.main();
    assert.deepEqual(Buffer.from(trace), readFileSync(scopes + ".out"));
  }
  for (const name of ["call", "fold", "reused", "arithmetic", "compound", "match"]) {
    reject("", /possible division by zero/, [...args, "../../tests/field-guards/fail/" + name + ".oil"]);
  }
}

function files(compile, reject, args, tmp) {
  const one = join(tmp, "constants-first.oil");
  const two = join(tmp, "constants-last.oil");
  const dest = join(tmp, "constants-failed.wasm");
  const entry = "export fn probe()->u8[0..=K]{K}// end";
  writeFileSync(one, entry);
  writeFileSync(two, "const K:u64=7*6;");
  for (const paths of [[one, two], [two, one]]) {
    assert.equal(compile("", undefined, [...args, ...paths]).api.probe(), 42n);
  }
  const prefix = "// λ\nconst K:u64=42";
  writeFileSync(two, prefix + "-43;");
  const at = Buffer.byteLength(entry + "\n" + prefix);
  reject("", new RegExp(`^input 2:2:15: possible underflow ${at}\\n$`),
    [...args, "--locations", one, two, "-o", dest]);
  assert(!existsSync(dest));
  // Input fragments can also divide an initializer.
  writeFileSync(one, "const K:u64=100-");
  writeFileSync(two, "58;" + entry);
  assert.equal(compile("", undefined, [...args, one, two]).api.probe(), 42n);
}

function limits(compile, reject, args) {
  const runtime = args.includes("--runtime");
  const max = runtime ? 16777216 : 65536;
  const loop = n => `fn main()->unit{for i in range(${n}){break}}`;
  const tooMany = runtime ? /range exceeds runtime limit/ : /range must be bounded by 65536/;
  compile(`const N:u64=${max / 2}*2;` + loop("N"), undefined, args).api.main();
  reject(`const N:u64=${max}+1;` + loop("N"), tooMany, args);
  // A known oversized count must fail even with runtime checks.
  compile(loop(`${max}|0`), undefined, args).api.main();
  reject(loop(`${max}|1`), tooMany, args);

  // Simultaneously fill all three declaration tables and the constant
  // stack while a function body is active. The plus counts as one entry.
  const rows = (n, make) => Array.from({ length: n }, (_, i) => make(i)).join("");
  const tables = rows(2048, i => `const C${i}:u64=${i};`) +
    rows(256, i => `record R${i}(v:u64);`) +
    rows(runtime ? 1023 : 255, i => `fn f${i}()->u64{C${i}}`);
  const input = n => tables + `export fn probe()->u64{
    let x:u64[0..=C2047+${"(".repeat(n)}1${")".repeat(n)}]=C2047;
    R255(x).v|f0()
  }`;
  assert.equal(compile(input(511), undefined, args).api.probe(), 2047n);
  reject(input(512), /constant expression nesting limit/, args);
}

export function constantTests(compile, reject, tmp) {
  const corpus = JSON.parse(readFileSync(join(tmp, "constants.json")));
  const expressions = JSON.parse(readFileSync(join(tmp, "folding.json")));
  for (const args of [[], ["--runtime"]]) {
    shared(compile, reject, args, tmp, corpus);
    folding(compile, reject, args, expressions);
    widths(compile, reject, args);
    guards(compile, reject, args);
    files(compile, reject, args, tmp);
    limits(compile, reject, args);
    const wide = `
      const MAX:u64=6148914691236517205*3;
      export fn probe(x:u64[0..=MAX])->result{if MAX==x{ok(x)}else{err(MAX)}}
    `;
    const { api } = compile(wide, undefined, [...args, "--wide-results"]);
    assert.deepEqual(api.probe(-1n), [0, -1n]);
    assert.deepEqual(api.probe(0n), [1, -1n]);
    for (const name of ["false", "while", "break", "continue", "let", "try", "ok", "err",
      "some", "none", "run", "defer", "and_then", "recover"]) {
      reject(`const ${name}:u64=1;fn main()->unit{}`, /^invalid constant name 6\n$/, args);
    }
    reject("fn recur()->u64[0..=recur()]{0}", /^call in constant expression 20\n$/, args);
    for (const body of [
      "let N=try ok(1);ok(N)",
      "match some(1){some(N){ok(N)}none{ok(0)}}",
      "fold i in range(2) with N=ok(0){N}",
    ]) reject(`const N:u64=1;fn f()->result{${body}}`, /shadowed binding/, args);
  }
}
