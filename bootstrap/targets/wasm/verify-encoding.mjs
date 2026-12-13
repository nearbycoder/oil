import assert from "node:assert/strict";

// Inspect just the section counts and local declarations we expect to
// compact. The runtime still validates and executes every module.
function section(bytes, id) {
  let offset = 8;
  function uint() {
    let value = 0,
      shift = 0;
    while (offset < bytes.length && shift < 35) {
      const b = bytes[offset++];
      value += (b & 127) * 2 ** shift;
      if ((b & 128) === 0) return value;
      shift += 7;
    }
    assert.fail("Invalid section length");
  }
  while (offset < bytes.length) {
    const tag = bytes[offset++];
    const size = uint();
    if (tag === id) return uint;
    offset += size;
  }
  assert.fail("Missing section " + id);
}

// Read the physical types independently of the source-level round trips.
// A record keeps its option tags as i32. In a result every inner tag is
// widened to i64 and only the outer tag is i32, even above eight slots.
function recordSignatures(compile) {
  const records = [], functions = [], layouts = new Set();
  for (let n = 1; n <= 16; n++) {
    const count = Math.min(4, Math.floor(n / 2));
    const tail = n - 2 * count;
    const fields = [];
    if (count) fields.push(`items:[option<bool>;${count}]`);
    if (tail) fields.push(`tail:[u64;${tail}]`);
    records.push(`record R${n}(${fields});`);
    functions.push(`fn copy${n}(x:R${n})->R${n}{x}`);
    layouts.add([...Array(count).fill([127, 126]).flat(), ...Array(tail).fill(126)].join());
    if (n < 16) {
      const type = `result<R${n},u64>`;
      functions.push(`fn pass${n}(x:${type})->${type}{x}`);
      layouts.add([127, ...Array(n).fill(126)].join());
    }
  }
  layouts.add(""); // main
  const source = [...records, ...functions, "fn main()->unit{}"].join("\n");
  for (const args of [[], ["--runtime"]]) {
    const { bytes, api } = compile(source, undefined, args);
    assert.deepEqual(Object.keys(api), ["main"]);
    const uint = section(bytes, 1);
    assert.equal(uint(), layouts.size);
    for (const layout of layouts) {
      assert.equal(uint(), 96);
      for (const side of ["parameters", "results"]) {
        assert.equal(Array.from({ length: uint() }, uint).join(), layout, side);
      }
    }
  }
}

export function encodingTests(compile) {
  recordSignatures(compile);
  const { api, bytes } = compile(`
export fn identity(x:u64)->u64 {x}
export fn pass(data:bytes)->bytes{data}
export fn tagged(status:result)->result{status}
export fn boolean(b:bool)->bool{b}
export fn positive(x:u64)->bool{x>0}
export fn pair(x:u64,y:bool)->u64{if y{x}else{0}}
export fn other(y:bool,x:u64)->u64{pair(x,y)}
`);
  // The packed adapter shares identity's type. The internal identity on
  // results has its own (i32, i64) -> (i32, i64) signature.
  assert.equal(section(bytes, 1)(), 6);
  assert.equal(api.pass(9n), 9n);
  assert.equal(api.tagged(5n), 5n);
  assert.equal(api.boolean(-1), 1);
  assert.equal(api.positive(0n), 0);
  assert.equal(api.other(1, 7n), 7n);
  const output = [];
  const imported = compile(
    `
fn log(b:bool)->unit needs{native,stdout}{if b {let v=emit_byte(42);}}
fn main()->unit needs{stdout,native}{log(true)}`,
    (b) => output.push(b),
  );
  assert.equal(section(imported.bytes, 1)(), 2);
  imported.api.main();
  assert.deepEqual(output, [42]);

  const locals = compile(`export fn first()->u64 {
    let x=20; let y=22; let r=ok(1);
    let p=true; let q=false;
    let z=x+y; let k=3;
    if p && !q {z} else {k}
  }`);
  assert.equal(locals.api.first(), 42n);
  const uint = section(locals.bytes, 10);
  assert.equal(uint(), 1);
  uint(); // body size
  assert.equal(uint(), 5);
  assert.deepEqual(Array.from({ length: 10 }, uint), [
    2, 126, 1, 127, 1, 126, 2, 127, 2, 126,
  ]);

  // Repeating a completed scope must not grow the function's local vector.
  const nested = `for y in range(2) {
    for x in range(3) {
      let high = x > y;
      let n = if high { let a=x+y; a } else { let a=y; a };
    };
  };`;
  const reused = compile(`export fn draw(base:u64)->u64 {
    ${nested.repeat(90)}
    base
  }`);
  assert.equal(reused.api.draw(811n), 811n);
  const local = section(reused.bytes, 10);
  assert.equal(local(), 1);
  local();
  assert.equal(local(), 3);
  assert.deepEqual(Array.from({ length: 6 }, local), [4, 126, 1, 127, 1, 126]);

  // Cross the 127 -> 128 signature index boundary using distinct types.
  const unique = Array.from({ length: 129 }, (_, i) => {
    const params = Array.from(
      { length: 8 },
      (_, j) => "v" + j + ":" + ((i >> j) & 1 ? "bool" : "u64"),
    );
    return "export fn f" + i + "(" + params.join(",") + ")->u64{" + i + "}";
  }).join("\n");
  const large = compile(unique);
  assert.equal(section(large.bytes, 1)(), 129);
  assert.equal(large.api.f128(0n, 0n, 0n, 0n, 0n, 0n, 0n, 1), 128n);

  // Cover every eight-field block layout. Signed block indices grow at
  // 64, and the result block after the last record has index 256.
  const records = [];
  const branches = [];
  for (let i = 0; i < 256; i++) {
    const flags = Array.from({ length: 8 }, (_, j) => (i >> j) & 1);
    const fields = flags.map((b, j) => `x${j}:${b ? "bool" : "u64"}`);
    const values = flags.map((b) => b ? "true" : "42");
    records.push(`record R${i}(${fields});`);
    const ctor = `R${i}(${values})`;
    branches.push(`if b {let x=if b {${ctor}} else {${ctor}};};`);
  }
  // Arrays use no nominal slots. Widths 2..7 add six block types.
  // Width 1 is inline and width 8 shares R0's all-i64 layout.
  const arrays = Array.from({ length: 8 }, (_, i) => {
    const row = `[${"42,".repeat(i + 1)}]`;
    return `let a${i}=if b {${row}} else {${row}};`;
  });
  const layouts = records.join("") + `
export fn probe(b:bool, r:result)->result {
    ${branches.join("")}
    let x=try r;
    ${arrays.join("")}
    ok(x)
}`;
  for (const mode of [[], ["--runtime"]]) {
    const many = compile(layouts, undefined, mode);
    assert.equal(section(many.bytes, 1)(), 265);
    assert.equal(many.api.probe(1, 84n), 84n);
    assert.equal(many.api.probe(0, 85n), 85n);
  }

  // Substitutions can produce every 2..8-word block signature using just
  // 33 declarations. Follow them with wider shapes, then look up a shape
  // again while a labeled constructor has live field-order scratch.
  const generic = [], blocks = [];
  for (let size = 2; size <= 8; size++) {
    const vars = [..."ABCD"].slice(0, size);
    const fixed = size - vars.length;
    for (let prefix = 0; prefix < 2 ** fixed; prefix++) {
      const name = "G" + size + "_" + prefix;
      const fields = Array.from({ length: size }, (_, j) =>
        "x" + j + ":" + (j < fixed ? ((prefix >> j) & 1 ? "bool" : "u64") : vars[j - fixed]));
      generic.push(`record ${name}<${vars}>(${fields});`);
      for (let bits = 0; bits < 2 ** vars.length; bits++) {
        const mask = prefix | (bits << fixed);
        const args = fields.map((_, j) => (mask >> j) & 1 ? "b" : "42");
        const row = `${name}(${args})`;
        blocks.push(`if b{let x=if b{${row}}else{${row}};};`);
      }
    }
  }
  for (let n = 1; n <= 8; n++) {
    generic.push(`record W${n}(left:[u64;8],right:[u64;${n}]);`);
    const row = `W${n}([0,1,2,3,4,5,6,7],[${"42,".repeat(n)}])`;
    blocks.push(`if b{let x=if b{${row}}else{${row}};};`);
  }
  const all = generic.join("") + `export fn last(b:bool)->u64{
    ${blocks.join("")}
    G2_0(x1:b,x0:(if b{G2_0(42,b)}else{G2_0(23,b)}).x0).x0
  }`;
  for (const mode of [[], ["--runtime"]]) {
    const { bytes, api } = compile(all, undefined, mode);
    assert.equal(section(bytes, 1)(), 517);
    assert.equal(api.last(1), 42n);
    assert.equal(api.last(0), 23n);
  }

  // Fill all 1,024 source slots. Distinct packed adapters, three writers
  // and all 22 unsigned array helpers coexist with the import and main.
  const exports = Array.from({ length: 1023 }, (_, i) => {
    const params = Array.from(
      { length: 10 },
      (_, j) => "v" + j + ":" + ((i >> j) & 1 ? "bool" : "u64"),
    );
    return `export fn a${i}(r:result,${params.join(",")})->result{
      let n=try r; ok(wrap_add(n,${i}))
    }`;
  }).join("\n");
  const updates = Array.from({ length: 7 }, (_, i) =>
    `let row${i}=array_with([1,2,3,4,5,6,7,8],${i},42);`).join("");
  const reads = Array.from({ length: 8 }, (_, i) =>
    `match array_get([${"42,".repeat(i + 1)}],${i}){ok(v){write(v)}err(e){write(e)}};`).join("");
  const sets = Array.from({ length: 7 }, (_, i) =>
    `match array_set([${"0,".repeat(i + 1)}],${i},1){ok(a){write(a[${i}])}err(e){write(e)}};`).join("");
  const trace = [];
  const full = compile(
    exports + `fn main()->unit needs{stdout}{write("ok ");${sets}${updates}${reads}print(-1);print(row6[6])}`,
    (b) => trace.push(b),
    ["--runtime"],
  );
  // The length-one set shares its signature with the length-two read
  // and its block type with ordinary numeric results.
  assert.equal(section(full.bytes, 1)(), 2077);
  assert.equal(section(full.bytes, 3)(), 2072);
  assert.equal(Object.keys(full.api).length, 1024);
  assert.equal(full.api.a0(-1n, ...Array(10).fill(0n)), -1n);
  assert.equal(full.api.a1022(84n, 0n, ...Array(9).fill(0)), 2128n);
  full.api.main();
  assert.equal(Buffer.from(trace).toString(), "ok " + "1".repeat(7) + "42".repeat(8) + "-1\n42\n");

  // Add every option helper alongside the existing writers, adapters
  // and u64 operations. All three payload types share the same helpers.
  const options = ["0", "false", '""'].flatMap(value =>
    Array.from({ length: 4 }, (_, i) => {
      const row = `[some(${value}),${"none,".repeat(i)}]`;
      const get = `let r=array_get(${row},${i});`;
      const set = i < 3 ? `let s=array_set(${row},${i},none);` : "";
      const fixed = i ? `let x=array_with(${row},0,none)[${i}];` : "";
      return `if true{${get}${set}${fixed}};`;
    })).join("");
  const allHelpers = compile(
    exports + `fn main()->unit needs{native,stdout}{
      ${options}${sets}${updates}${reads}print(-1);
      match format(0,8,f"ok{42}{-1}"){ok(text){print(text)}err(code){print(code)}}
    }`,
    b => trace.push(b),
    ["--runtime"],
  );
  // Four reads, three sets, three suffix updates and three projections.
  // Three format writers share one signature. The format snapshot uses
  // the same (i64,i64) -> (i32,i64) signature as a one-element read.
  assert.equal(section(allHelpers.bytes, 3)(), 2072 + 13 + 4);
  assert.equal(section(allHelpers.bytes, 1)(), 2077 + 13 + 1);
  assert.equal(allHelpers.api.a1022(84n, 0n, ...Array(9).fill(0)), 2128n);
  trace.length = 0;
  allHelpers.api.main();
  assert.equal(Buffer.from(trace).toString(), "1".repeat(7) + "42".repeat(8) + "-1\nok42-1\n");
}
