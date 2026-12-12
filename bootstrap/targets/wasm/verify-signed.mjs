import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";

const min = -(1n << 63n);
const max = -min - 1n;

function standaloneSource(label, source) {
  // Only the last row is called. The complete native table exceeds
  // standalone's 256 functions, even before expanding the widths.
  if (label === "capacity" || label === "narrow-capacity")
    return source.slice(source.lastIndexOf("fn row"));
  // Both loops have an unconditional break on their first iteration.
  if (label === "flow" || label === "narrow-proofs")
    return source.replace("while ", "if ").replace("; break }", " }");
  return source;
}

function oracle(compile, reject, tmp) {
  const { programs, rejected } = JSON.parse(readFileSync(join(tmp, "signed.json")));
  const runtime = ["--runtime"];
  const bundle = readFileSync(join(tmp, "compiler.oil"));
  const initial = compile(bundle, undefined, runtime).bytes;
  const image = rebuild(new WebAssembly.Module(initial), bundle);
  assert.deepEqual(Buffer.from(image), initial);
  const compiler = new WebAssembly.Module(image);

  for (const { label, parts, expected, expanded } of programs) {
    const output = [], standaloneOutput = [];
    for (const source of parts) {
      const { api, bytes } = compile(source, b => output.push(b), runtime);
      assert.deepEqual(Buffer.from(rebuild(compiler, Buffer.from(source))), bytes, label);
      api.main();
      const plain = standaloneSource(label, source);
      const standalone = compile(plain, b => standaloneOutput.push(b));
      if (plain === source) assert.deepEqual(standalone.bytes, bytes, label);
      if (expanded) {
        assert.deepEqual(compile(expanded, () => {}, runtime).bytes, bytes, label);
        assert.deepEqual(compile(standaloneSource(label, expanded), () => {}).bytes, standalone.bytes, label);
      }
      standalone.api.main();
    }
    assert.equal(Buffer.from(output).toString(), expected, label);
    assert.deepEqual(standaloneOutput, output, label);
  }

  for (const [marked, message] of rejected) {
    const source = marked.replace("@", "") + " fn main()->unit{}";
    // Generics and function-typed parameters fail at their syntax in Wasm.
    const [reason, offset] = message === "invalid type argument" ? ["(", source.indexOf("<")]
      : message === "expected unrestricted callback scalar" ? ["expected identifier", source.indexOf("fn(") + 2]
      : [message, marked.indexOf("@")];
    const error = `${reason} ${offset}`;
    reject(source, error + "\n");
    reject(source, error + "\n", runtime);
    assert.throws(() => rebuild(compiler, Buffer.from(source)),
      e => e instanceof SyntaxError && e.message === error && e.offset === offset);
  }
}

// Fill the final parameter and return pairs without using the native
// compiler's smaller side-table limits. All writers coexist with main.
function capacity(compile, reject, args, count) {
  const params = Array.from("abcdefghijklmnop", k => k + ":i64[-1..=1]");
  const rows = Array.from({ length: count - 1 }, (_, i) =>
    `fn r${i}(${params})->i64[-1..=1]{p}`).join("");
  const source = last => `fn main()->unit needs{stdout}{
    write("x"); print(r${count - 2}(${"0,".repeat(15)}${last})); print(18446744073709551615)
  }${rows}`;
  const output = [];
  const { api } = compile(source(-1), b => output.push(b), args);
  assert.deepEqual(Object.keys(api), ["main"]);
  api.main();
  assert.equal(Buffer.from(output).toString(), "x-1\n18446744073709551615\n");
  reject(source(-2), /argument outside declared range/, args);
  reject(source(0).replace(/\[-1\.\.=1\]\{p\}$/, "[0..=1]{p}"), /return outside declared range/, args);
  reject(source(0) + "fn extra()->i64{0}", /too many functions/, args);
  reject(`fn f(${params},q:i64)->unit{}`, /too many parameters/, args);
}

// A proof that accidentally drops an endpoint can still pass the native
// positive cases. Exclude each extreme in turn and require a range error.
function intervals(compile, reject, args) {
  const rows = [
    ["x+y", -10n, 3n], ["x-y", -1n, 12n], ["x*y", -35n, 21n],
    ["x/y", -2n, 1n], ["x%y", -3n, 5n], ["-x", -5n, 3n],
    ["y%3", -2n, 0n], ["x%-2", -1n, 1n],
    [`z%${min}`, -max, max], ["z/2", min / 2n, max / 2n],
  ];
  const signature = "(x:i64[-3..=5],y:i64[-7..=-2],z:i64)";
  const main = "fn main()->unit{}";
  const valid = [];
  for (const [expr, lo, hi] of rows) {
    const fn = (name, a, b) => `fn ${name}${signature}->i64[${a}..=${b}]{${expr}}`;
    valid.push(fn("f" + valid.length, lo, hi));
    for (const source of [fn("f", lo + 1n, hi), fn("f", lo, hi - 1n)]) {
      reject(source + main, /^return outside declared range 3\n$/, args);
    }
  }
  compile(valid.join("") + main, undefined, args);
}

function narrowGuards(compile, reject, args, tmp) {
  const path = join(tmp, "narrow.oil");
  const dest = join(tmp, "narrow.wasm");
  for (const width of [8, 16, 32]) {
    const t = `i${width}`;
    const lo = -(2 ** (width - 1)), hi = -lo - 1;
    const row = `record R(flag:option<bool>,x:${t});`;
    // The false arm excludes the minimum. Negating the same value
    // outside the guard still needs a wider destination.
    const source = `${row}
      fn flip(r:R)->${t}{if ${lo}==r.x {${hi}} else {-r.x}}
      fn main()->unit needs{stdout}{
        let r=R(none,${lo});
        print(flip(r)); print(flip(R(x:${hi},..r))); print(-r.x)
      }`;
    const out = [];
    compile(source, b => out.push(b), args).api.main();
    assert.equal(Buffer.from(out).toString(), `${hi}\n${-hi}\n${-lo}\n`);

    const prefix = `// ${t}\n`;
    const call = `fn take(a:i8,b:u8,x:${t}[-1..=1])->unit{}`;
    for (const [marked, reason] of [
      [`fn @f(x:${t})->${t}{if x!=${lo}{let n:${t}=-x;};-x}`, "return outside declared range"],
      [`fn @f(x:${t})->${t}{if x!=${lo} || true{-x}else{0}}`, "return outside declared range"],
      [row + `fn f(a:R,b:R)->R{if a.x>${lo}{R(x:@-b.x,..b)}else{a}}`, "field outside declared range"],
      [`fn f(x:${t})->unit{if x!=${lo}{@print(-x)}}`, "missing effect"],
      [`fn f(x:${t})->unit{let n=some(@x);}`, "invalid option payload type"],
      [`fn f(x:${t})->result{@ok(x)}`, "argument type mismatch: result requires a u64 payload"],
      [`enum E{X(u64)}fn f(x:${t})->E{E.X(@x)}`, "variant payload type mismatch"],
      [`fn f()->unit{take(-1,0,@true)}` + call, "expected i64 argument"],
      [`fn f()->unit{take(-1,0,)@}` + call, "wrong argument count"],
    ]) {
      const at = marked.indexOf("@");
      writeFileSync(path, prefix + marked.replace("@", "") + " fn main()->unit{}");
      const error = `input 1:2:${at + 1}: ${reason} ${prefix.length + at}\n`;
      reject("", error, [...args, "--locations", path, "-o", dest]);
      assert(!existsSync(dest));
    }
  }
}

function interactions(compile, reject, args, tmp) {
  const source = `
    record Row(okay:bool, x:i64, y:u8);
    fn main()->unit needs{stdout}{
      print(read(relay(ok(Row(y:1,x:${min},okay:true)))));
      print(read(relay(err(false))));
      let n:i64=1-2;
      print(-n); print(if false {let u=9; 1} else {-3});
      print(scale(-4)*9+scale(2));
      write(${min}); write(" "); print(18446744073709551615)
    }
    fn scale(x:i64[-4..=4])->i64[-4..=4] needs{stdout}{print(x);x}
    fn relay(r:result<Row,bool>)->result<Row,bool>{
      let row=try r;
      if row.x<0 {ok(Row(x:row.x+1,..row))} else {ok(row)}
    }
    fn read(r:result<Row,bool>)->i64{
      match r {ok(row){if row.okay {row.x} else {0}} err(e){-5}}
    }`;
  const out = [];
  compile(source, b => out.push(b), args).api.main();
  assert.equal(Buffer.from(out).toString(), `${min + 1n}\n-5\n1\n-3\n-4\n2\n-34\n${min} 18446744073709551615\n`);

  const path = join(tmp, "refused-signed.oil");
  const dest = join(tmp, "refused-signed.wasm");
  for (const [marked, reason] of [
    ["fn f()->i64{g()@+1} fn g()->i64{0}", "possible i64 overflow"],
    ["fn f(d:i64)->i64{if d!=0{1@/d}else{0}}", "possible division by zero"],
    ["fn f(x:i64)->i64{if x<0{0}else{x@+1}}", "possible i64 overflow"],
    ["fn f(x:i64[-2..=3])->unit{if x-1<0{let @n:i64[-2..=-1]=x;}}", "binding outside declared range"],
    ["record R(n:i64);fn f(x:R,y:R)->i64{if -1>=x.n{y.n@+1}else{0}}", "possible i64 overflow"],
    ["record R(n:i64);fn f(x:R)->i64{if x.n<0{R(..x).n@+1}else{0}}", "possible i64 overflow"],
    ["record R(n:i64[-3..=-1]);fn f(x:R)->R{R(n:@0,..x)}", "field outside declared range"],
    ["const C:u64=1;fn f(x:i64[@C..=2])->unit{}", "expected i64 decimal literal"],
    ["const C:u64=1;fn f()->i64{1+C@}", "operator type mismatch"],
    ["fn f()->i64{let x=1; @-x}", "negation expects i64"],
    ["fn f()->unit{let x=1;let y=if true{x}else{-2}@;}", "branch type mismatch"],
    ["fn f(x:i64)->unit{for i in range(x@){}}", "expected u64 range"],
    ["fn f(x:i64)->u64 needs{native}{@cell(x)}", "invalid arguments"],
  ]) {
    const error = `${reason} ${marked.indexOf("@")}\n`;
    writeFileSync(path, marked.replace("@", "") + " fn main()->unit{}");
    reject("", error, [...args, path, "-o", dest]);
    assert(!existsSync(dest));
  }
}

export function signedTests(compile, reject, tmp) {
  oracle(compile, reject, tmp);
  for (const [args, count] of [[[], 256], [["--runtime"], 1024]]) {
    capacity(compile, reject, args, count);
    intervals(compile, reject, args);
    narrowGuards(compile, reject, args, tmp);
    interactions(compile, reject, args, tmp);
  }
}
