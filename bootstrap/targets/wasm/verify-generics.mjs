import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";

const modes = [[], ["--runtime"]];

function execute(compile, compiler, source, expected) {
  const image = Buffer.from(rebuild(compiler, Buffer.from(source)));
  for (const args of modes) {
    const output = [];
    const { api, bytes } = compile(source, b => output.push(b), args);
    assert.deepEqual(bytes, image);
    api.main();
    assert.equal(Buffer.from(output).toString(), expected);
  }
  return image;
}

export function genericTests(compile, reject, compiler) {
  for (const name of ["box", "inference"]) {
    const path = "../../tests/generic-options/pass/" + name;
    execute(compile, compiler, readFileSync(path + ".oil"), readFileSync(path + ".out", "utf8"));
  }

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
      print(slice_len(Row(..v).key))
    }`, "PVB-VP4\n42\n7\n");

  const box = "record Box<T>(v:option<T>);";
  for (const [body, message] of [
    ["fn f()->unit{let x=@Box(none);}", "cannot infer option payload"],
    ["fn f(x:Box<@slice>)->unit{}", "invalid option payload type"],
    ["fn f(x:Box<@u8>)->unit{}", "invalid type argument"],
    ["fn f(x:Box<bool>)->Box<bool>{Box(v:some(1),..@x)}", "record update base type mismatch"],
    ["record Other<T>(v:option<T>);fn f(x:Other<bool>)->Box<bool>{Box(..@x)}",
      "record update base type mismatch"],
    ["fn f()->unit{let x=Row(true,some(1),@some(false),2);}", "type argument mismatch"],
    ["fn f()->unit{let x=Row(1,some(1),none,@0);}", "field outside declared range"],
    ["fn f()->unit{let x=@Box(if true{none}else{none});}",
      "cannot infer option payload"],
  ]) {
    const marked = decl + box + body + "fn main()->unit{}";
    const offset = marked.indexOf("@");
    const source = marked.replace("@", "");
    const error = message + " " + offset;
    for (const args of modes) reject(source, error + "\n", args);
    assert.throws(() => rebuild(compiler, Buffer.from(source)),
      e => e instanceof SyntaxError && e.message === error && e.offset === offset);
  }
}
