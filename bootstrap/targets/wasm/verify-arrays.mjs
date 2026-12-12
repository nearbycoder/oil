import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";

const modes = [[], ["--runtime"]];

// Check byte offsets in both generator modes and in the rebuilt compiler.
const setFailures = [
  ["fn f()->unit{let r=array_set(@);}", "expected an array argument"],
  ["fn f()->unit{let r=array_set(@0,1,2);}", "expected an array"],
  ["fn f()->unit{let r=array_set([0]@);}", "expected array index argument"],
  ["fn f()->unit{let r=array_set([0],@,1);}", "expected expression"],
  ["fn f()->unit{let r=array_set([0],1@);}", "expected replacement element"],
  ["fn f()->unit{let r=array_set([0],1,@);}", "expected expression"],
  ["fn f()->unit{let r=array_set([0],1,2,@3);}", "expected ) after array operation"],
  ["fn f()->unit{let r=array_set(@[0,1,2,3,4,5,6,7],0,9);}", "array_set result supports at most 7 elements"],
  ["fn f(a:[u64;8])->unit{let r=array_set(@a,8,9);}", "array_set result supports at most 7 elements"],
  ["fn f()->result<@[u64;2*4],u64>{err(1)}", "invalid result payload type"],
  ["fn f()->result<[@bool;1],u64>{err(1)}", "array element type must be u64"],
  ["fn f()->result<u64,@[u64;1]>{ok(1)}", "invalid result payload type"],
  ["fn f()->result<@[u64;1],bool>{ok([1])}", "invalid result payload type"],
  ["fn f()->result<[u64;1],@u64[0..=1]>{ok([1])}", "invalid result payload type"],
  ["fn f()->result<[u64;1],u64>{@ok(1)}", "result payload type mismatch"],
  ["fn f()->result<[u64;1],u64>{@ok([1,2])}", "result payload type mismatch"],
  ["fn f()->result<[u64;1],u64>{@err([1])}", "result payload type mismatch"],
  ["fn f()->result{array_set([1],0,2)}@", "return type mismatch"],
  ["fn f()->unit{let r:result<[u64;2],u64>=array_set([1],0,2)@;}", "binding type mismatch"],
  ["fn f()->unit{let r:result<[u64;1],u64>=array_get([1],0)@;}", "binding type mismatch"],
  ["record R(v:u64);fn g(r:result<R,u64>)->unit{}fn f()->unit{g(@array_set([1],0,2))}",
    "result argument mismatch"],
  ["fn f()->result<u64,bool>{let a=@try array_set([1],0,2);ok(a[0])}", "try error type mismatch"],
  ["fn f()->result{let a=try array_set([1],0,2);ok(1@/a[0])}", "possible division by zero"],
  ["fn f()->u64{match array_set([1],0,2){ok(a){a[0]}err(i){i@+1}}}", "possible addition overflow"],
  ["fn f()->unit{let r=array_set([1],@f(),0);}", "recursive call cycle"],
  ["fn f()->unit{let r=array_set([1],0,@f());}", "recursive call cycle"],
  ["fn f()->unit{let r=array_set([1],@cell(0),0);}", "missing effect"],
  ["fn f()->unit{let r=array_set([1],1,@cell(0));}", "missing effect"],
  ["const array_set:u64=0;fn f()->unit{let r=@array_set([1],0,2);}", "constant is not callable"],
  ...["true", "-1", '"x"', "[0]", "ok(0)", "some(0)"].flatMap(v => [
    [`fn f()->unit{let r=array_set([0],@${v},2);}`, "array index must be u64"],
    [`fn f()->unit{let r=array_set([0],1,@${v});}`, "array replacement type mismatch"],
  ]),
  ...["continue", "break"].flatMap(jump => ["if true{@" + jump + ";0}else{1},2",
    "1,if true{@" + jump + ";2}else{3}"].map(operands => [
    `fn f()->unit{for i in range(2){let r=array_set([0],${operands});}}`, "loop control with pending operands"])),
];

function shared(compile, reject, tmp, compiler) {
  const { programs, cases, scoped } = JSON.parse(readFileSync(join(tmp, "arrays.json")));
  const images = new Map();
  for (const { name, source, output } of programs) {
    const image = Buffer.from(rebuild(compiler, Buffer.from(source)));
    for (const args of modes) {
      if (name === "update-loop" && !args.includes("--runtime")) {
        reject(source, /range must be bounded by 65536/, args);
        continue;
      }
      const trace = [];
      const { api, bytes } = compile(source, b => trace.push(b), args);
      assert.deepEqual(bytes, image, name);
      assert.deepEqual(Object.keys(api), ["main"]);
      api.main();
      assert.equal(Buffer.from(trace).toString(), output, name);
    }
    images.set(name, image);
  }
  // All 36 slots cross a call in each direction. Array type IDs and
  // constant expressions must leave no trace in the Wasm representation.
  assert.deepEqual(images.get("arrays"), images.get("records"));
  assert.deepEqual(images.get("update-literal"), images.get("update-computed"));

  for (const args of modes) {
    for (const paths of [scoped.paths, [...scoped.paths].reverse()]) {
      const trace = [];
      compile("", b => trace.push(b), [...args, ...paths]).api.main();
      assert.equal(Buffer.from(trace).toString(), scoped.output);
    }
  }

  for (const [marked, message, code] of [...cases, ...setFailures]) {
    const source = marked.replace("@", "") + "fn main()->unit{}";
    // Native --must-use checks a result bound inside an element. Wasm
    // accepts unused bindings, but still checks every element expression.
    if (code === "discarded-result") {
      for (const args of modes) compile(source, undefined, args).api.main();
      continue;
    }
    // Generic functions and borrow statements stop at their syntax.
    const [reason, offset] = message === "invalid type argument"
      ? ["generic functions are unsupported", source.indexOf("<")]
      : message === "cannot write to slice while borrowed" ? ["unknown binding", source.indexOf("borrow")]
      : [message, marked.indexOf("@")];
    const error = `${reason} ${offset}`;
    for (const args of modes) reject(source, error + "\n", args);
    assert.throws(() => rebuild(compiler, Buffer.from(source)),
      e => e instanceof SyntaxError && e.message === error && e.offset === offset);
  }
}

function calls(compile, reject, args) {
  // Every output call is inside a literal. Even the discarded suffix
  // needs the import, and indexing a nested literal must resume the scan.
  const trace = [];
  compile(`
    record Row(n:u64);
    fn main()->unit needs{native,stdout}{
      let a=[emit_byte(65),[emit_byte(66),emit_byte(67)][0],emit_byte(68),];
      if [later()][0]==1 {
        let row=Row(n:[emit_byte(69),a[2]][0]);
      }
    }
    fn later()->u64{1}`, b => trace.push(b), args).api.main();
  assert.equal(Buffer.from(trace).toString(), "ABCDE");

  // Top-level option and result tags use locals but do not consume
  // argument words. The two arrays contribute fourteen of the sixteen.
  const source = `
    export fn probe(r:result)->result{
      let a=choose([1,2,3,4,5,6,7,8],r,[9,10,11,12,13,14],some(20));
      ok(wrap_add(a[0],a[1]))
    }
    fn choose(a:[u64;8],r:result,b:[u64;6],q:option<u64>)->[u64;2]{
      let extra=match q{some(x){x} none{0}};
      match r{ok(v){[wrap_add(v,a[7]),wrap_add(extra,b[5])]} err(e){[e,b[0]]}}
    }`;
  const { probe } = compile(source, undefined, args).api;
  assert.equal(probe(0n), 84n);
  assert.equal(probe(3n), 20n);
  const wide = [...args, "--wide-results"];
  assert.deepEqual(compile(source, undefined, wide).api.probe(1, -1n), [0, 8n]);
  reject(source.replace("q:option<u64>", "q:option<u64>,x:bool"), /too many argument slots/, args);
  reject("export fn f(a:[u64;1])->u64{a[0]}", /export requires scalar parameters/, wide);
  reject("export fn f()->[u64;1]{[1]}", /export requires scalar return/, wide);
}

function updates(compile, args) {
  // Each element runs before the replacement, even when it is overwritten
  // or when only a different element of the result is read.
  const trace = [];
  compile(`
    fn main()->unit needs{stdout}{
      let a=array_with([sample(1),sample(2),sample(3)],1,sample(4));
      print(array_with(array_with(a,0,sample(5)),2,sample(6))[1]);
      print(a[0]); print(a[2])
    }
    fn sample(x:u64)->u64 needs{stdout}{write(x);x}
  `, b => trace.push(b), args).api.main();
  assert.equal(Buffer.from(trace).toString(), "1234564\n1\n3\n");

  // A parameter remains readable by name. The inner loop may transfer
  // control without abandoning the outer update's saved words.
  const probe = `export fn probe(array_with:u64)->u64{
    let a=[array_with,9];
    let b=array_with(a,0,if true{for i in range(2){break};42}else{0});
    wrap_add(b[0],a[0])
  }`;
  assert.equal(compile(probe, undefined, args).api.probe(13n), 55n);

  // Keep the middle argument's call dependency for an ordinary function,
  // even if both that function and the callee are declared later.
  const ordinary = `export fn probe()->u64{array_with([7],later(),1)[0]}
    fn array_with(a:[u64;1],i:u64,x:u64)->[u64;1]{[wrap_add(i,x)]}
    fn later()->u64{41}`;
  const { api, bytes } = compile(ordinary, undefined, args);
  assert.equal(api.probe(), 42n);
  assert.deepEqual(bytes, compile(ordinary.replaceAll("array_with", "custom"), undefined, args).bytes);
}

function reads(compile, args, tmp) {
  // The packed adapter is the only boundary with a 63-bit payload.
  // Calling the same export from Oil must preserve both full-width arms.
  const source = `
    export fn pick(x:u64,i:u64)->result{
      let array_get=[x,0,42];
      let r:result<u64,u64>=array_get(array_get,i);
      let v=try r;
      ok(v)
    }
    export fn payload(x:u64,i:u64)->u64{
      match pick(x,i){ok(v){v}err(e){e}}
    }
    export fn nested(i:u64)->result{
      let a=[10,20,30];
      let alias=a;
      let copy=fold k in range(2) with b=a{array_with(b,1,wrap_add(b[1],1))};
      let v=try array_get(copy,match array_get([1,0],i){ok(j){j}err(e){e}});
      ok(wrap_add(alias[1],v))
    }`;
  const packed = compile(source, undefined, args).api;
  const wide = compile(source, undefined, [...args, "--wide-results"]).api;
  const high = 1n << 63n;
  for (const x of [0n, high - 1n, high, 2n * high - 1n]) {
    for (const i of [0n, 1n, 2n, 3n, 2n ** 32n + 2n, high, x]) {
      const tag = Number(i >= 3n);
      const value = tag ? i : [x, 0n, 42n][Number(i)];
      const word = BigInt.asIntN(64, value);
      assert.deepEqual(wide.pick(x, i), [tag, word]);
      assert.equal(packed.payload(x, i), word);
      if (value < high) assert.equal(packed.pick(x, i), BigInt.asIntN(64, 2n * value + BigInt(tag)));
      else assert.throws(() => packed.pick(x, i), WebAssembly.RuntimeError);
    }
  }
  assert.deepEqual(wide.nested(0n), [0, 42n]);
  assert.deepEqual(wide.nested(1n), [0, 30n]);
  assert.deepEqual(wide.nested(-1n), [1, -1n]);

  // A visible declaration wins even at the same arity and result type.
  const caller = "export fn probe()->result{array_get([1],later())}fn later()->u64{41}";
  const helper = "fn array_get(a:[u64;1],i:u64)->result{ok(wrap_add(i,a[0]))}";
  for (const ordinary of [caller + helper, helper + caller]) {
    const { api, bytes } = compile(ordinary, undefined, args);
    assert.equal(api.probe(), 84n);
    assert.deepEqual(bytes, compile(ordinary.replaceAll("array_get", "custom"), undefined, args).bytes);
  }
  const owner = join(tmp, "get-owner.oil");
  const other = join(tmp, "get-other.oil");
  writeFileSync(owner, "fn index()->u64{array_get()}private fn array_get()->u64{1}");
  writeFileSync(other, "export fn probe()->result{array_get([0,42],index())}");
  for (const files of [[owner, other], [other, owner]]) {
    assert.equal(compile("", undefined, [...args, ...files]).api.probe(), 84n);
  }

  // A jump can leave the receiver, or target a loop inside the index.
  const trace = [];
  compile(`fn main()->unit needs{stdout}{
    for i in range(3){
      match array_get(if i==0{continue;[0]}else{[42]},
          if i==1{for j in range(2){break};0}else{i}){
        ok(v){print(v)} err(e){print(e)}
      }
    }
  }`, b => trace.push(b), args).api.main();
  assert.equal(Buffer.from(trace).toString(), "42\n2\n");
}

function checkedUpdates(compile, reject, args, tmp) {
  const source = `
    export fn edit(i:u64,x:u64)->result{
      let array_set=[10,20,30];
      let b=try array_set(array_set,i,x);
      array_get(b,i)
    }
    export fn payload(i:u64,x:u64)->u64{
      match edit(i,x){ok(v){v}err(e){e}}
    }
    export fn carry(i:u64)->result{
      let first=if i==0{
        let a=try array_set([0],i,40);
        array_set([0,0],1,a[0])
      }else{
        let a=try array_set([0],i,1);
        array_set([0,0],0,a[0])
      };
      let last=try fold k in range(2) with state=first{
        let a=try state;
        array_set(a,1,wrap_add(a[1],1))
      };
      ok(last[1])
    }`;
  const packed = compile(source, undefined, args).api;
  const wide = compile(source, undefined, [...args, "--wide-results"]).api;
  assert.equal(packed.edit(1n, 42n), 84n);
  assert.equal(packed.edit(3n, 42n), 7n);
  for (const i of [0n, 2n, (1n << 32n) + 1n, 1n << 63n, -1n]) {
    const hit = i >= 0n && i < 3n;
    const word = hit ? -2n : BigInt.asIntN(64, i);
    assert.deepEqual(wide.edit(i, -2n), [Number(!hit), word]);
    assert.equal(packed.payload(i, -2n), word);
    if (word < 0n) assert.throws(() => packed.edit(i, -2n), WebAssembly.RuntimeError);
  }
  assert.deepEqual(wide.carry(0n), [0, 42n]);
  assert.deepEqual(wide.carry(-1n), [1, -1n]);
  for (const flags of [args, [...args, "--wide-results"]]) {
    reject("export fn f(r:result<[u64;1],u64>)->unit{}", /cannot export typed result/, flags);
    reject("export fn f()->result<[u64;1],u64>{ok([0])}", /cannot export typed result/, flags);
  }

  // Even a later declaration with the exact builtin signature wins.
  const caller = `export fn probe()->result{let b=try array_set([1],later(),2);ok(b[0])}
    fn later()->u64{40}`;
  const helper = "fn array_set(a:[u64;1],i:u64,x:u64)->result<[u64;1],u64>{ok([wrap_add(i,x)])}";
  for (const ordinary of [caller + helper, helper + caller]) {
    const { api, bytes } = compile(ordinary, undefined, args);
    assert.equal(api.probe(), 84n);
    assert.deepEqual(bytes, compile(ordinary.replaceAll("array_set", "custom"), undefined, args).bytes);
  }
  const owner = join(tmp, "set-owner.oil");
  const other = join(tmp, "set-other.oil");
  writeFileSync(owner, "fn index()->u64{array_set()}private fn array_set()->u64{1}");
  writeFileSync(other, "export fn probe()->result{let a=try array_set([0,1],index(),42);ok(a[1])}");
  for (const files of [[owner, other], [other, owner]]) {
    assert.equal(compile("", undefined, [...args, ...files]).api.probe(), 84n);
  }

  // A jump can leave a receiver or target a loop inside the replacement.
  const trace = [];
  compile(`fn main()->unit needs{stdout}{
    for i in range(3){
      match array_set(if i==0{continue;[0]}else{[1]},sat_sub(i,1),
          if i==1{for j in range(2){break};42}else{0}){
        ok(a){print(a[0])}err(e){print(e)}
      }
    }
  }`, b => trace.push(b), args).api.main();
  assert.equal(Buffer.from(trace).toString(), "42\n1\n");
}

function capacity(compile, reject, args) {
  const wide = "[1,2,3,4,5,6,7,8]";
  const bindings = Array.from({ length: 8 }, (_, i) => `let a${i}=${wide};`).join("");
  const source = `export fn probe(b:bool)->u64{
    if b {42} else {let a=${wide};a[7]}
  }`;
  // Repeated sibling blocks recycle all 64 slots. Reads from a computed
  // array and a binding both work without a temporary at the limit.
  const full = `export fn full()->u64{
    ${`if true {${bindings}};`.repeat(10)}
    ${bindings}
    wrap_add((a7)[7],a0[0])
  }`;
  assert.equal(compile(full, undefined, args).api.full(), 9n);
  const updated = full.replace("wrap_add((a7)[7],a0[0])",
    "array_with((a7),0,array_with((a0),1,42)[1])[0]");
  assert.equal(compile(updated, undefined, args).api.full(), 42n);
  const read = `export fn full()->result{${bindings}array_get(array_with((a7),1,42),a0[0])}`;
  assert.equal(compile(read, undefined, args).api.full(), 84n);
  // No extra caller slots for a checked update. Two seven-word array
  // results and two scalar tagged values reach the 16-word call limit.
  const pair = "result<[u64;7],u64>";
  const set = `fn full()->${pair}{${bindings}array_set([0,1,2,3,4,5,6],a7[5],42)}
    fn pick(a:${pair},b:${pair},c:result,d:option<bool>)->result{
      let x=try a;let y=try b;let i=try c;array_get(x,i)
    }
    export fn probe()->result{pick(full(),full(),ok(6),some(true))}`;
  assert.equal(compile(set, undefined, args).api.probe(), 84n);
  reject(set.replace("d:option<bool>", "d:option<bool>,e:u64"), /too many argument slots/, args);
  reject(full.replace("wrap_add", "let extra=[0];wrap_add"), /too many local slots/, args);
  const deep = n => "(".repeat(n) + "7" + ")".repeat(n);
  const index = n => source.replace("a[7]", `a[${deep(n)}]`);
  assert.equal(compile(index(512), undefined, args).api.probe(0), 8n);
  reject(index(513), /constant expression nesting limit/, args);
  const update = n => source.replace("a[7]", `array_with(a,${deep(n)},42)[7]`);
  assert.equal(compile(update(512), undefined, args).api.probe(0), 42n);
  reject(update(513), /constant expression nesting limit/, args);
}

function diagnostics(compile, reject, args, tmp) {
  for (const [marked, reason] of [
    ["fn f()->u64{[0,@f()][0]}", "recursive call cycle"],
    ["fn f()->[u64;@f()]{[1]}", "call in constant expression"],
    ["fn f()->u64{[f2(),0][@f()]}fn f2()->u64{0}", "call in constant expression"],
    ["fn f(a:[u64;1])->u64{a[@f(a)]}", "call in constant expression"],
    ["fn f()->u64{array_with([0],(@f()),1)[0]}", "call in constant expression"],
    ["fn f()->u64{array_with(if true{let r:result<u64,u64>=ok(1);[g(),2]}else{[1,2]}," +
      "1+@g2(f()),3)[0]}fn g()->u64{1}", "call in constant expression"],
    ["fn f()->u64{array_with([@f()],0,1)[0]}", "recursive call cycle"],
    ["fn f()->u64{array_with([1],0,@f())[0]}", "recursive call cycle"],
    ["fn f()->u64{array_with([1],@f(),1)[0]}fn array_with(a:[u64;1],i:u64,x:u64)->[u64;1]{[x]}",
      "recursive call cycle"],
    ["fn f()->u64{array_with(1)}fn array_with(x:u64)->u64{@missing}", "unknown binding"],
    ["const array_with:u64=0;fn f()->u64{@array_with([1],0,2)[0]}", "constant is not callable"],
    ["fn f()->unit{for i in range(2){let a=[1,2];let b=array_with(a,0,if true{@break;1}else{0});}}",
      "loop control with pending operands"],
    ["fn f()->result{array_get(@)}", "expected an array argument"],
    ["fn f()->result{array_get(@,0)}", "expected expression"],
    ["fn f()->result{array_get([1]@)}", "expected array index argument"],
    ["fn f()->result{array_get([1],@)}", "expected expression"],
    ["fn f()->result{array_get([1],0,@1)}", "expected ) after array operation"],
    ["fn f()->result{array_get(@0,0)}", "expected an array"],
    ["record R(x:u64);fn f()->result{array_get(@R(1),0)}", "expected an array"],
    ...["true", "-1", '"x"', "[1]", "ok(1)", "some(1)"].map(value =>
      [`fn f()->result{array_get([0],@${value})}`, "array index must be u64"]),
    ["fn f()->result{array_get([1,@cell(0)],0)}", "missing effect"],
    ["fn f()->result{array_get([1],@later())}fn later()->u64 needs{native}{0}", "missing effect"],
    ["fn f()->result{array_get([1],@f())}", "recursive call cycle"],
    ["fn f()->result{array_get([@f()],0)}", "recursive call cycle"],
    ["fn f()->u64{array_get(1)}fn array_get(x:u64)->u64{@missing}", "unknown binding"],
    ["const array_get:u64=0;fn f()->result{@array_get([1],0)}", "constant is not callable"],
    ["fn f(i:u64)->result{array_get([1],i@+1)}", "possible addition overflow"],
    ["fn f()->unit{array_get([1],0);@}", "unused expression"],
    ["fn f()->unit{let v:u64=array_get([1],0)@;}", "binding type mismatch"],
    ["fn f()->result<bool,u64>{array_get([1],0)}@", "return type mismatch"],
    ["fn f()->result<u64,bool>{let v=@try array_get([1],0);ok(v)}", "try error type mismatch"],
    ["fn f()->result{let v=try array_get([1],0);ok(9@/v)}", "possible division by zero"],
    ["fn f()->u64{match array_get([1],0){ok(v){v}err(e){e@+1}}}", "possible addition overflow"],
    ["fn f()->u64{match array_get([1],0){ok(v){v}@}}", "missing match arm: expected err"],
    ...["continue", "break"].map(jump => [
      `fn f()->unit{for i in range(2){let r=array_get([1],if true{@${jump};1}else{0});}}`,
      "loop control with pending operands"]),
    ["fn f()->u64{[0,@missing()][0]}", "unknown function"],
    ["fn f()->u64{[0,@g()][0]}fn g()->u64 needs{stdout}{1}", "missing effect"],
    ["fn f()->u64{[0,1][1]@/([2][0])}", "possible division by zero"],
    ["fn f(a:[u64;1])->u64{if a[0]>0{9@/a[0]}else{0}}", "possible division by zero"],
    ["fn f(a:[u64;2])->u64{a[0]@[0]}", "expected an array"],
    ["fn f(a:[u64@,1])->unit{}", "expected ; before array length"],
    ["fn f(a:[u64;1@)->unit{}", "expected ] after array length"],
    ["fn f()->u64{[0][0@}", "expected ] after array index"],
    ["record R(x:[u64;@0]);", "array length must be 1..8"],
    ["fn f()->unit{let a=some(@[1]);}", "invalid option payload type"],
    ["fn f()->result{@ok([1])}", "argument type mismatch: result requires a u64 payload"],
    ["fn f()->unit{for i in range(2){let a=[0,if true{@continue;1}else{2}];}}",
      "loop control with pending operands"],
    ["fn f(a:[u64;2],b:[u64;1])->unit{}fn g()->unit{@f([1,2],[3,wrap_add(4,5),6])}",
      "array argument mismatch"],
  ]) {
    reject(marked.replace("@", "") + "fn main()->unit{}", `${reason} ${marked.indexOf("@")}\n`, args);
  }

  const first = join(tmp, "array-constants.oil");
  const second = join(tmp, "array-use.oil");
  const dest = join(tmp, "array-rejected.wasm");
  const constants = "const N:u64=2*2;";
  const start = "// λ\nexport fn probe()->u64{let a:[u64;N]=[1,2,3,42];";
  writeFileSync(first, constants);
  for (const [prefix, end, expected] of [
    [start + "a[", "]}", 42n],
    [start + "array_with(a,", ",41)[3]}", 41n],
  ]) {
    writeFileSync(second, prefix + "(N-1)&3" + end);
    assert.equal(compile("", undefined, [...args, second, first]).api.probe(), expected);
    writeFileSync(second, prefix + "N" + end);
    const offset = Buffer.byteLength(constants + "\n" + prefix);
    const column = prefix.split("\n")[1].length + 1;
    reject("", `input 2:2:${column}: array index out of bounds ${offset}\n`,
      [...args, "--locations", first, second, "-o", dest]);
    assert(!existsSync(dest));
  }
}

export function arrayTests(compile, reject, tmp, compiler) {
  shared(compile, reject, tmp, compiler);
  for (const args of modes) {
    calls(compile, reject, args);
    updates(compile, args);
    reads(compile, args, tmp);
    checkedUpdates(compile, reject, args, tmp);
    capacity(compile, reject, args);
    diagnostics(compile, reject, args, tmp);
  }
}
