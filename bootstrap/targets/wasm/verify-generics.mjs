import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { basename, join } from "node:path";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";

const modes = [[], ["--runtime"]];

function execute(compile, compiler, source, expected, flags = modes) {
  const image = Buffer.from(rebuild(compiler, Buffer.from(source)));
  for (const args of flags) {
    const output = [];
    const { api, bytes } = compile(source, b => output.push(b), args);
    assert.deepEqual(bytes, image);
    api.main();
    assert.equal(Buffer.from(output).toString(), expected);
  }
  return image;
}

function failure(reject, compiler, source, message, offset, paths = []) {
  assert(offset >= 0);
  const error = message + " " + offset;
  for (const args of modes) reject(paths.length ? "" : source, error + "\n", [...args, ...paths]);
  assert.throws(() => rebuild(compiler, Buffer.from(source)),
    e => e instanceof SyntaxError && e.message === error && e.offset === offset);
}

function shared(compile, reject, compiler, tmp) {
  const { programs, failures } = JSON.parse(readFileSync(join(tmp, "generics.json")));
  const images = {};
  for (const [name, { path, output }] of Object.entries(programs)) {
    const source = readFileSync(path);
    // The original native generic matrix exceeds standalone by 865 bytes.
    // The smaller options matrix still exercises all 81 substitutions there.
    if (name === "generic") reject(source, "source too large 65536\n");
    images[name] = execute(compile, compiler, source, output,
      name === "generic" ? [["--runtime"]] : modes);
  }
  assert.deepEqual(images.generic, images.concrete);

  const dest = join(tmp, "rejected-generic.wasm");
  for (const { path, message, offset } of failures) {
    const source = readFileSync(path, "utf8");
    const name = basename(path);
    // Older native fixtures reject concrete instantiations in a result.
    // Wasm also has no --must-use check on the result parameter.
    const concrete = message === "invalid result payload type" &&
      /result<Box<(?:u64|bool)>,\s*(?:u64|bool)>/.test(source);
    if (name === "unread.oil" || concrete) {
      const image = Buffer.from(rebuild(compiler, Buffer.from(source)));
      for (const args of modes) assert.deepEqual(compile(source, undefined, args).bytes, image);
      continue;
    }
    // The Wasm grammar rejects abstract functions and borrow syntax first.
    // Ordinary option calls point at the argument, and scalar/option
    // return mismatches point just past the body.
    const generic = source.match(/\bfn \w+(?=<)/);
    let reason = message, at = offset;
    if (generic) {
      reason = "generic functions are unsupported";
      at = generic.index + generic[0].length;
    } else if (name === "some-borrow.oil") {
      reason = ":";
      at = source.indexOf("s:slice");
    } else if (source.includes("borrow ")) {
      reason = "unknown binding";
      at = source.indexOf("borrow ");
    } else if (name === "projected-call.oil") {
      at = source.indexOf("x.item");
    } else if (name === "projection.oil" || name === "wrong-projection.oil") {
      at = source.indexOf("fn main");
    }
    failure(reject, compiler, source, reason, at, [path, "-o", dest]);
    assert(!existsSync(dest));
  }
}

// Put all 16 i32/i64 permutations through the same declaration, then
// compare with 16 concrete layouts. Exercise parameter offsets as well
// as the first word that determines the Wasm type of each binding.
function layouts(compile, compiler, generic) {
  const records = generic ? ["record R<D,A,C,B>(a:A,b:B,c:C,d:D);"] : [];
  const helpers = [], body = [], output = [];
  for (let i = 0; i < 16; i++) {
    const name = generic ? "R" : "R" + i;
    const keys = [..."abcd"];
    const types = keys.map((_, j) => (i >> j) & 1 ? "bool" : "u64");
    const ty = generic ? `R<${types[3]},${types[0]},${types[2]},${types[1]}>` : name;
    if (!generic) records.push(`record ${name}(${keys.map((k, j) => k + ":" + types[j])});`);
    helpers.push(`fn f${i}(x:${ty},flag:bool,y:${ty})->${ty}{
      let z=if flag{x}else{y};
      fold k in range(2) with v=z{${name}(d:y.d,a:y.a,..v)}
    }`);
    const row = b => name + "(" + types.map((t, j) => t === "bool" ? b : j + (b ? 10 : 20)) + ")";
    body.push(`if true{let z:${ty}=f${i}(${row(false)},true,${row(true)});`);
    for (const [j, k] of keys.entries()) {
      const replaced = j === 0 || j === 3;
      body.push(types[j] === "bool" ? `print(if z.${k}{1}else{0});` : `print(z.${k});`);
      output.push(types[j] === "bool" ? Number(replaced) : j + (replaced ? 10 : 20));
    }
    body.push("};");
  }
  const source = [...records, ...helpers, "fn main()->unit needs{stdout}{", ...body, "}"].join("\n");
  return execute(compile, compiler, source, output.join("\n") + "\n");
}

export function genericTests(compile, reject, compiler, tmp) {
  shared(compile, reject, compiler, tmp);
  assert.deepEqual(layouts(compile, compiler, true), layouts(compile, compiler, false));

  const decl = "record Row<V,K>(key:K,item:option<V>,old:option<V>,n:u8[1..=4]);";
  execute(compile, compiler, decl + `
    fn trace(s:bytes)->bytes needs{stdout}{write(s);s}
    fn base()->Row<bytes,bool> needs{stdout}{write("B");Row(false,some("v"),none,2)}
    fn clear(x:Row<bytes,bool>)->Row<bytes,bool>{Row(old:x.item,item:none,..x)}
    fn main()->unit needs{stdout}{
      let x=Row(old:some(trace("P")),item:some(trace("V")),..base());
      let y=clear(x);
      match y.item{some(a){write(a)}none{write("-")}};
      match y.old{some(a){write(a)}none{write("-")}};
      match x.old{some(a){write(a)}none{write("-")}};
      print(8/y.n);
      let r:Row<bool,u64>=Row(42,none,none,4);
      let q=Row(old:none,item:some(false),..r);
      match q.item{some(b){print(if b{0}else{q.key})}none{print(1)}};
      let v=Row(item:none,n:3,key:packed_slice(0,7),old:some(1));
      print(slice_len(Row(..v).key));
      print(Row(old:none,item:some(trace("A")),key:true,n:1,..base()).n)
    }`, "PVB-VP4\n42\n7\nAB1\n");

  const box = "record Box<T>(v:option<T>);";
  for (const [body, message] of [
    ["record Bad<@x>(v:x);", "invalid type parameter"],
    ["record Bad<@>(v:bool);", "invalid type parameter"],
    ["record Bad<@Row>(v:Row);", "invalid type parameter"],
    ["const T:u64=1;record Bad<@T>(v:T);", "invalid type parameter"],
    ["fn f(x:Box<bool>)->Box<u64>{Box(v:none,..@x)}", "record update base type mismatch"],
    ["fn f(x:Box<u64>)->Box<bytes>{Box(v:some(\"txt\"),..@x)}", "record update base type mismatch"],
    ["fn g(x:Box<u64>)->unit{}fn f()->unit{@g(Box(some(false)))}", "record argument mismatch"],
    ["fn g(x:Box<u64>)->unit{}fn f()->unit{@g(Box(some(\"abc\")))}", "record argument mismatch"],
    ["fn f(x:Row<bool,u64>)->Row<u64,bool>{Row(key:true,item:some(1),old:none,n:1,..@x)}",
      "record update base type mismatch"],
    ["fn f()->unit{let x=Row(@[1],some(1),none,2);}", "invalid type argument"],
    ["fn f()->unit{let x=Row(@some(1),some(1),none,2);}", "invalid type argument"],
    ["fn f()->unit{let x=Row(@-1,some(1),none,2);}", "invalid type argument"],
    ["fn f()->unit{let x=Row(true,some(1),@some(false),2);}", "type argument mismatch"],
    ["fn f()->unit{let x=Row(true,some(1),none,@false);}", "record field type mismatch"],
    ["fn f()->unit{let x=Row(1,some(1),none,@0);}", "field outside declared range"],
    ["fn f()->unit{let x=Box(fold i in range(1) with v=none@{some(1)});}", "invalid accumulator"],
    ["fn f()->unit{let a=Box(some(1));let b=Box(v:none,..a);"
      + "match b.v{some(n){let x=1@/n;}none{}}}", "possible division by zero"],
  ]) {
    const marked = decl + box + body + "fn main()->unit{}";
    failure(reject, compiler, marked.replace("@", ""), message, marked.indexOf("@"));
  }
}
