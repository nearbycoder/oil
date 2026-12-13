import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";
import { execute, failure } from "./fixtures.mjs";

const modes = [[], ["--runtime"]];

function shared(compile, reject, compiler, tmp) {
  const { programs, rejected } = JSON.parse(readFileSync(join(tmp, "iteration.json")));
  for (const { path, output } of programs) {
    // Wasm takes ordinary slice parameters. The loop itself borrows the view.
    const source = readFileSync(path, "utf8").replace("borrow data:", "data:");
    execute(compile, compiler, source, output);
  }
  for (const { path, code, message, offset } of rejected) {
    // Standalone requires a proved byte at the writer in the helper,
    // which is declared after the rejected call in these fixtures.
    const source = Buffer.from(readFileSync(path, "utf8").replace("packed_set(5,n)", "packed_set(5,n&255)"));
    if (code === "discarded-result") {
      // Wasm has no --must-use.
      const expected = Buffer.from(rebuild(compiler, source));
      for (const args of modes) assert.deepEqual(compile(source, undefined, args).bytes, expected);
    } else if (source.includes("borrow v=")) {
      failure(reject, compiler, tmp, source, "unknown binding", source.indexOf("borrow v="));
    } else if (source.includes("f:fn(")) {
      failure(reject, compiler, tmp, source, "expected identifier", source.indexOf("f:fn(") + 4);
    } else {
      failure(reject, compiler, tmp, source, message, offset);
    }
  }
}

function jumps(compile, compiler) {
  const source = `
    fn main()->unit needs{stdout}{
      for x in [trace(1),trace(2),trace(3)]{write(x);break};
      let x=4; print(x);
      for i,n in [some(0),none,some(2),some(3)]{
        match n{some(v){if v==2{break};write(v)}none{continue}};
        write(i)
      };
      for b in bytes("é"){let byte:u8=b;write(byte)};
      for i,b in (if true{bytes(1)}else{""}){let ix:u8=i;write(ix);print(b)};
      let range=[7];
      for j in range {print(j)};
      let z=fold k in range(3) with total=0{
        for outer in [1,2,3] {
          for inner in (if outer==1{continue;[1]}else{[2]}) {
            if inner==2{break}; write(0)
          };
          write(outer)
        };
        wrap_add(total,k)
      };
      print(z)
    }
    fn trace(x:u64)->u64 needs{stdout}{write(x);x}
    fn bytes(n:u64)->bytes{for b in bytes("x"){};"A"}`;
  const output = "12314\n00195169065\n7\n2323233\n";
  const image = execute(compile, compiler, source, output);
  assert.deepEqual(execute(compile, compiler, source.replaceAll('bytes("', '("'), output), image);
}

function slices(compile, compiler) {
  execute(compile, compiler, `
    fn copy(b:u8)->unit needs{native}{let n=packed_set(4,b);}
    fn main()->unit needs{native,stdout}{
      let last=packed_set(33554431,255);
      for b in packed_slice(33554432,0){print("empty")};
      for b in subslice(packed_slice(0,1),1,1){print("invalid")};
      for b in slice(packed_slice(33554431,1)){let byte:u8=b;print(byte)};
      let src=packed_slice(0,4);
      let alias=subslice(src,1,3);
      let stored=packed_set(2,42);
      for i,b in alias{
        let ix:u64[0..=2]=i;
        if ix==0{continue};
        for c in slice(packed_slice(6,1)){copy(b);break};
        let moved=packed_copy(0,2,1);
        let empty=packed_copy(1,0,0);
        break
      };
      let after=packed_set(2,9);
      print(packed_get(0));print(packed_get(4));print(after);
      for i,b in packed_slice(0,33554432){if i==33554431{print(b)}}
    }`, "255\n42\n42\n9\n255\n");

  execute(compile, compiler, `
    fn main()->unit needs{native,stdout}{
      for i in range(65536){let fill=put_cell(i,1);};
      let n=put_cell(65536,255);
      for i,b in bytes_from_cells(0,65537){if i==65536{print(b)}}
    }`, "255\n", [["--runtime"]]);
}

function errors(reject, compiler, tmp) {
  const overlap = "write overlaps borrowed slice";
  const indirect = "cannot prove helper write disjoint from borrowed slice";
  const helper = `
    fn edit(n:u64)->unit needs{native}{let x=packed_set(11,n&255);}
    fn effect(n:u64,b:bool)->result needs{native}{edit(n);ok(n)}`;
  for (const [operation, message, flags] of [
    ["let a=@packed_put_word(4,0);", overlap],
    ["let a=@packed_copy(9,0,3);", overlap],
    ["let a=@put_cell(1,0);", overlap],
    ['let a=@bytes_to_cells("x",1,1);', overlap, [["--runtime"]]],
    ["let a=@slice_put(base,3,b);", "cannot write to slice while borrowed"],
    ["@edit(b)", indirect],
    ["let p=defer(effect,b);let r=@run(p,true);", indirect],
  ]) {
    const source = helper + `fn main()->unit needs{native}{
      let base=packed_slice(8,8);let alias=base;
      for b in subslice(alias,3,1){${operation}}
    }`;
    failure(reject, compiler, tmp, source.replace("@", ""), message, source.indexOf("@"), flags);
  }
}

export function iterationTests(compile, reject, compiler, tmp) {
  shared(compile, reject, compiler, tmp);
  jumps(compile, compiler);
  slices(compile, compiler);
  errors(reject, compiler, tmp);
}
