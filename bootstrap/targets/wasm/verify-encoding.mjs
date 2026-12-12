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

export function encodingTests(compile) {
  const { api, bytes } = compile(`
export fn identity(x:u64)->u64 {x}
export fn pass(data:bytes)->bytes{data}
export fn tagged(status:result)->result{status}
export fn boolean(b:bool)->bool{b}
export fn positive(x:u64)->bool{x>0}
export fn pair(x:u64,y:bool)->u64{if y{x}else{0}}
export fn other(y:bool,x:u64)->u64{pair(x,y)}
`);
  assert.equal(section(bytes, 1)(), 5);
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
  assert.equal(uint(), 3);
  assert.deepEqual(Array.from({ length: 6 }, uint), [3, 126, 2, 127, 2, 126]);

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
}
