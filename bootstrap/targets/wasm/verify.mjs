import { snapshotTests } from "./verify-snapshots.mjs";
import { packedTests } from "./verify-packed.mjs";
import { sliceTests } from "./verify-slices.mjs";
import { runtimeTests } from "./verify-runtime.mjs";
import { encodingTests } from "./verify-encoding.mjs";
import { stdoutTests } from "./verify-stdout.mjs";
import { pageTests } from "./verify-page.mjs";
import { dripTests } from "./verify-drip.mjs";
import { memoryTests } from "./verify-memory.mjs";
import { bytesTests } from "./verify-bytes.mjs";
import { libraryTests } from "./verify-library.mjs";
import { forwardTests } from "./verify-forward.mjs";
import { privateTests } from "./verify-private.mjs";
import { rangeTests } from "./verify-ranges.mjs";
import { signedTests } from "./verify-signed.mjs";
import { arrayTests } from "./verify-arrays.mjs";
import { optionArrayTests } from "./verify-option-arrays.mjs";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";
import { constantTests } from "./verify-const.mjs";
import { loopControlTests } from "./verify-loop-control.mjs";
import { iterationTests } from "./verify-iteration.mjs";
import { interpolationTests } from "./verify-interpolation.mjs";
import { recordTests } from "./verify-records.mjs";
import { recordOptionTests } from "./verify-record-options.mjs";
import { recordArrayTests } from "./verify-record-arrays.mjs";
import { genericTests } from "./verify-generics.mjs";
import { enumTests } from "./verify-enums.mjs";
import { genericEnumTests } from "./verify-generic-enums.mjs";
import { guardTests } from "./verify-guards.mjs";
import { wildcardTests } from "./verify-wildcards.mjs";
import { tryTests } from "./verify-try.mjs";
import { typedTests } from "./verify-typed.mjs";
import { wideTests } from "./verify-wide.mjs";
import { optionTests } from "./verify-options.mjs";
import { optionResultTests } from "./verify-option-results.mjs";
import { moduleTests } from "./verify-modules.mjs";
// Exercise the emitted binary with the standard WebAssembly API, without WASI.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import {
  existsSync,
  readFileSync,
  statSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { join } from "node:path";

const [tmp, host, ...guest] = process.argv.slice(2);
const runners = [[host], ...(guest.length ? [guest] : [])];
// Give emulated compiler processes a separate, bounded wall clock budget
// on busy builders. The native compiler and Wasm execution keep their limits.
const guestTimeout = Number(process.env.OIL_WASM_GUEST_TIMEOUT_MS ?? 15000);
assert(Number.isSafeInteger(guestTimeout) && guestTimeout >= 1 && guestTimeout <= 120000,
  "OIL_WASM_GUEST_TIMEOUT_MS must be an integer from 1 through 120000");
const mask = (1n << 64n) - 1n;
const u64 = (n) => BigInt.asUintN(64, n);
let modules = 0;
let rejected = 0;

function run([program, ...prefix], input, args = [], status = 0) {
  const r = spawnSync(program, [...prefix, ...args], {
    input,
    env: { PATH: "", LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH ?? "" },
    timeout: prefix.length ? guestTimeout : 15000,
  });
  if (r.error) throw r.error;
  assert.equal(r.status, status, r.stderr.toString() || r.signal);
  if (status === 0) assert.equal(r.stderr.length, 0);
  else assert.equal(r.stdout.length, 0);
  return r;
}

function compile(source, sink, args = []) {
  const bytes = runners.map((command) => run(command, source, args).stdout);
  if (guest.length) assert.deepEqual(bytes[0], bytes[1]);
  assert(WebAssembly.validate(bytes[0]));
  const mod = new WebAssembly.Module(bytes[0]);
  const imports = sink
    ? [{ module: "oil", name: "emit_byte", kind: "function" }]
    : [];
  assert.deepEqual(WebAssembly.Module.imports(mod), imports);
  if (sink) assert.throws(() => new WebAssembly.Instance(mod, {}), TypeError);
  modules++;
  return {
    api: new WebAssembly.Instance(mod, sink ? { oil: { emit_byte: sink } } : {})
      .exports,
    bytes: bytes[0],
  };
}

function reject(source, message, args = []) {
  const diagnostics = runners.map((command) =>
    run(command, source, args, 2).stderr.toString(),
  );
  if (guest.length) assert.equal(diagnostics[0], diagnostics[1]);
  if (typeof message === "string") assert.equal(diagnostics[0], message);
  else assert.match(diagnostics[0], message);
  rejected++;
}

snapshotTests(compile, reject);
packedTests(compile, reject);
sliceTests(compile, reject, join(tmp, "slices"));
runtimeTests(compile, reject);
encodingTests(compile);
stdoutTests(compile, reject, join(tmp, "stdout"), join(tmp, "event"));
pageTests(tmp, run);
bytesTests(compile, reject);
dripTests(compile, join(tmp, "game"), join(tmp, "pixels"));
memoryTests(compile, reject);
libraryTests(compile, run, runners, join(tmp, "expected-lib"));
forwardTests(compile, reject);
privateTests(compile, reject, tmp);
rangeTests(compile, reject, tmp);
// Check the same corpora with a compiler that has rebuilt itself in Wasm.
const bundle = readFileSync(join(tmp, "compiler.oil"));
const initial = compile(bundle, undefined, ["--runtime"]).bytes;
const image = rebuild(new WebAssembly.Module(initial), bundle);
assert.deepEqual(Buffer.from(image), initial);
const compiler = new WebAssembly.Module(image);
signedTests(compile, reject, tmp, compiler);
arrayTests(compile, reject, tmp, compiler);
optionArrayTests(compile, reject, tmp, compiler);
constantTests(compile, reject, tmp);
loopControlTests(compile, reject, tmp);
iterationTests(compile, reject, compiler, tmp);
interpolationTests(compile, reject, compiler, tmp);
recordTests(compile, reject);
recordOptionTests(compile, reject, tmp);
recordArrayTests(compile, reject, compiler, tmp);
genericTests(compile, reject, compiler, tmp);
enumTests(compile, reject, tmp);
genericEnumTests(compile, reject, compiler, tmp);
guardTests(compile, reject, tmp);
wildcardTests(compile, reject, tmp);
tryTests(compile, reject, join(tmp, "try"));
typedTests(compile, reject, tmp);
wideTests(compile, reject);
optionTests(compile, reject, tmp);
optionResultTests(compile, reject, compiler);
moduleTests(compile, reject, tmp);

const { api, bytes } = compile(readFileSync("example.oil"));
assert.deepEqual(Object.keys(api), [
  "tick",
  "average",
  "admit",
  "offset",
  "mix",
  "fingerprint",
  "balance",
]);
const values = [
  api.tick(1023n, 2n),
  api.average(100n, 0n),
  api.average(mask, 3n),
  api.admit(2n, 3n),
  api.offset(1023n, 1023n),
  u64(api.mix(mask, 1n)),
  u64(api.fingerprint(42n)),
  u64(api.balance(mask - 1n, 5n, 1n)),
  u64(api.balance(5n, 0n, 6n)),
];
assert.equal(
  values.join("\n") + "\n",
  readFileSync(join(tmp, "expected"), "utf8"),
);

// Check writes to a new pathname, refusal to replace existing data and
// rejection before the output path is opened.
for (const [idx, runner] of runners.entries()) {
  const dest = join(tmp, `example ${idx}.wasm`);
  const output = ["example.oil", "-o", dest];
  assert.deepEqual(run(runner, "", ["example.oil"]).stdout, bytes);
  assert.equal(run(runner, "", output).stdout.length, 0);
  assert.equal(statSync(dest).mode & 0o111, 0);
  assert.deepEqual(readFileSync(dest), bytes);
  writeFileSync(dest, "keep");
  run(runner, "", output, 2);
  assert.equal(readFileSync(dest, "utf8"), "keep");
  symlinkSync(dest + ".absent", dest + ".link");
  run(runner, "", ["example.oil", "-o", dest + ".link"], 2);
  assert.equal(existsSync(dest + ".absent"), false);
  writeFileSync(dest + ".oil", "export fn bad()->u64 { 1/0 }");
  run(runner, "", [dest + ".oil", "-o", dest + ".bad"], 2);
  assert.equal(existsSync(dest + ".bad"), false);
  run(runner, "", ["example.oil", "-x", dest + ".bad"], 2);
}

// A module can span files. Newlines terminate a comment at an input boundary.
const lib = join(tmp, "lib.oil");
const consumer = join(tmp, "consumer.oil");
const helper = "fn foo()->u64 { 42 } // no trailing newline";
const exported = "export fn x()->u64 { foo() }";
writeFileSync(lib, helper);
writeFileSync(consumer, exported);
const joined = compile(helper + "\n" + exported);
assert.equal(joined.api.x(), 42n);
for (const args of [[], ["--runtime"]]) {
  const reverse = compile("", undefined, [...args, consumer, lib]);
  assert.equal(reverse.api.x(), 42n);
  assert.deepEqual(reverse.bytes, compile(exported + "\n" + helper, undefined, args).bytes);
}
for (const runner of runners) {
  assert.deepEqual(run(runner, "", [lib, consumer]).stdout, joined.bytes);
  assert.match(
    run(runner, "", [lib, lib + ".missing"], 2).stderr.toString(),
    /cannot open/,
  );
  writeFileSync(consumer, exported.padEnd(65536 - helper.length - 1));
  assert.deepEqual(run(runner, "", [lib, consumer]).stdout, joined.bytes);
  assert.match(
    run(runner, "", [lib, consumer, lib], 2).stderr.toString(),
    /source too large 65536/,
  );
  writeFileSync(consumer, exported);
}
reject(" ".repeat(4095) + "\0", /zero byte in source 4095/);
reject(" ".repeat(4096) + "\0", /zero byte in source 4096/);

const bits = compile(`
export fn ones(x:u64)->u64{count_ones(x)}
export fn leading(x:u64)->u64{leading_zeros(x)}
export fn trailing(x:u64)->u64{trailing_zeros(x)}
export fn width(x:u64)->u64{64-leading_zeros(x)}
`).api;
for (let i = 0n; i < 64n; i++) {
  const x = 1n << i;
  assert.equal(bits.ones(x), 1n);
  assert.equal(bits.ones(mask ^ x), 63n);
  assert.equal(bits.leading(x), 63n - i);
  assert.equal(bits.trailing(x), i);
  assert.equal(bits.width(x), i + 1n);
}
assert.equal(bits.leading(0n), 64n);
assert.equal(bits.trailing(0n), 64n);
assert.equal(bits.ones(0n), 0n);
reject("export fn bad()->u64{leading_zeros(true)}", /argument type mismatch/);
reject("export fn bad()->u64{count_ones(1,2)}", /wrong argument count/);
reject("export fn trailing_zeros()->u64{0}", /reserved function/);

const tagged = compile(`
fn identity(status:result)->result { status }
export fn pack(n:u64, failed:bool)->result {
    let payload = n & 9223372036854775807;
    let r:result = if failed { err(payload) } else { ok(payload) };
    identity(r)
}
export fn unchanged(r:result)->result {
    fold i in range(2) with state=r { state }
}
`).api;
for (const n of [0n, 1n, 42n, 1n << 62n, mask >> 1n, mask]) {
  assert.equal(u64(tagged.pack(n, 0)), u64(n << 1n));
  assert.equal(u64(tagged.pack(n, 1)), u64((n << 1n) | 1n));
  assert.equal(u64(tagged.unchanged(n)), n);
}
reject("export fn f()->result{err(false)}", /argument type mismatch/);
reject("export fn f()->u64{ok(0)}", /return type mismatch/);
reject("export fn f()->bool{ok(0)==ok(0)}", /expected u64/);
reject("export fn f(r:result)->result{r+1}", /operand type mismatch/);
reject(
  "export fn f()->result{fold i in range(3) with state=ok(0) { 1 }}",
  /fold type changed/,
);

const matches = compile(`
export fn payload(r:result)->u64 { match r { ok(v){v} err(e){e} } }
export fn success(r:result)->bool { match r { ok(v){true} err(e){false} } }
export fn nest(r:result)->result {
  match r { ok(v){match err(v){ok(x){err(x)} err(e){err(e)}}} err(e){ok(e)} }
}
export fn cut(r:result)->u64 { let d=match r { ok(v){3} err(e){5} }; 15/d }
export fn step(r:result)->result {
  fold i in range(3) with state=r {
    match state { ok(v){ok(wrap_add(v,1) & 255)} err(e){err(e)} }
  }
}
`).api;
for (const n of [0n, 1n, 2n, 3n, 1n << 63n, mask - 1n, mask]) {
  assert.equal(matches.payload(n), n >> 1n);
  assert.equal(matches.success(n), Number((n & 1n) === 0n));
  assert.equal(u64(matches.nest(n)), n ^ 1n);
  assert.equal(matches.cut(n), n & 1n ? 3n : 5n);
  assert.equal(u64(matches.step(n)), n & 1n ? n : (n + 6n) & 510n);
}
reject("export fn f()->u64{match 3{ok(v){v} err(e){e}}}", /expected result/);
reject(
  "export fn f()->u64{match ok(1){ok(v){v} err(e){v}}}",
  /unknown binding/,
);
reject(
  "export fn f()->bool{match ok(1){ok(v){true} err(e){e}}}",
  /match branches have different types/,
);
reject("export fn f()->u64{match ok(1){ok(v){v}}}", /err/);
reject(
  "export fn f()->u64{let n=match err(1){ok(v){1} err(e){0}}; 1/n}",
  /division by zero/,
);

const ranges = compile(`
fn ring(x:u64)->u64 { wrap_add(4, x & 15) }
fn mask(x:u64)->u64 { wrap_mul(ring(x), 2) }
export fn upper(b:bool)->u64 { 38 - mask(if b { 13 } else { 15 }) }
export fn divide(n:u64)->u64 { 100 / wrap_sub(ring(n), 1) }
export fn large(x:u64)->u64 { x * 1 }
export fn room(n:u64)->u64 { 65535 - (n / 281474976710656) }
export fn clipped(n:u64)->u64 { 1 / sat_add(n,1) }
`).api;
assert.equal(ranges.upper(0), 0n);
assert.equal(ranges.upper(1), 4n);
assert.equal(ranges.divide(2n), 20n);
assert.equal(u64(ranges.large(mask)), mask);
assert.equal(ranges.room(mask), 0n);
assert.equal(ranges.clipped(mask), 0n);
reject("export fn f(n:u64)->u64{1/wrap_add(n,1)}", /division by zero/);
reject("export fn f()->u64{wrap_sub(0,1)+1}", /addition overflow/);
reject(
  "fn d(x:bool)->u64{if x{1}else{0}} export fn f()->u64{1/d(false)}",
  /division by zero/,
);
reject("export fn f()->u64{9223372036854775808*2}", /multiplication overflow/);

const order = compile(`
export fn distance(a:u64,b:u64)->u64 { if a > b { a-b } else { if a < b { b-a } else { 0 } } }
export fn gap(a:u64,b:u64)->u64 { if b >= a { 0 } else { a-1-b } }
export fn reverse(a:u64,b:u64)->u64 { if a <= b { 0 } else { wrap_sub(a,1)-b } }
`).api;
for (const a of [0n, 1n, 7n, mask])
  for (const b of [0n, 1n, 3n, mask]) {
    assert.equal(u64(order.distance(a, b)), a > b ? a - b : b - a);
    assert.equal(u64(order.gap(a, b)), a > b ? a - b - 1n : 0n);
    assert.equal(u64(order.reverse(a, b)), a > b ? a - b - 1n : 0n);
  }
for (const expr of [
  "if a>b{b-a}else{0}",
  "if a>b{a-1-1-b}else{0}",
  "if a>b{a-c}else{0}",
  "if a>b||true{a-b}else{0}",
  "if a>b{(if true{c}else{a})-b}else{0}",
  "if a>b{a-b}else{a-b}",
  "let k=if a>b{a-b}else{0}; a-b",
  "if a>b{(a&0)-b}else{0}",
  "if a>b{a-wrap_add(b,1)}else{0}",
])
  reject(`export fn f(a:u64,b:u64,c:u64)->u64{${expr}}`, /underflow/);

const unit = compile(`
fn pass()->unit{}
fn test(flag:bool)->unit{if flag { pass() }; if flag {} else { pass() }}
export fn maybe(r:result)->unit{match r {ok(n){test(n>1)} err(e){}}}
fn main()->unit{test(true); pass(); let x=1;}
`).api;
assert.equal(unit.main(), undefined);
assert.equal(unit.maybe(0n), undefined);
assert.equal(unit.maybe(1n), undefined);
reject("fn main(x:u64)->unit{}", /expected fn main/);
reject("export fn main()->unit{}", /expected fn main/);
reject("fn main()->u64{1}", /expected fn main/);
reject("export fn f(u:unit)->unit{}", /unit argument/);
reject("fn noop()->unit{} fn main()->unit{let x=noop();}", /cannot bind unit/);
reject("fn main()->unit{1;}", /unused expression/);
reject("fn main()->unit{if true{2}}", /missing else/);
reject("fn main()->unit{if true{}else{false}}", /branch type mismatch/);
reject(
  "fn noop()->unit{} fn main()->unit{fold i in range(1) with n=noop(){noop()}}",
  /invalid accumulator/,
);

const loops = compile(`
fn step(x:u64)->unit{let ignored=wrap_add(x, 1);}
export fn repeat(n:u64)->unit {
  for i in range(n & 65535) {
    if i%2 == 0 { step(i+1) }
  }
}
export fn nested()->u64{
  for i in range(8) { for j in range(i+1) { step(i*8+j) } };
  fold row in range(5) with n=0 {
    for col in range(row) {step(col)};
    wrap_add(n,row)
  }
}
`).api;
assert.equal(loops.repeat(0n), undefined);
assert.equal(loops.repeat(65535n), undefined);
assert.equal(loops.nested(), 10n);
reject("fn main()->unit{for i in range(0){1}}", /for requires unit/);
reject("fn main()->unit{for i in range(65537){}}", /bounded by 65536/);
reject("fn main()->unit{for i in range(true){}}", /expected u64 range/);
reject("fn main()->unit{for i in range(2){};let x=i;}", /unknown binding/);
reject("fn main()->unit{for i in range(2){let x=1/i;}}", /division by zero/);
reject(
  "fn main()->unit{for i in range(2){for i in range(1){}}}",
  /duplicate binding/,
);

const ops = compile(`
    // Cover guarded division, operator precedence, and block-local inference.
    fn allowed(n:u64, d:u64)->bool { d != 0 && n >= d }
    export fn rem(n:u64,d:u64)->u64 { if 0 < d { n % d } else { n } }
    export fn div(n:u64,d:u64)->u64 { if d != 0 { n / d } else { 0 } }
    export fn rev(n:u64,d:u64)->u64 { if 0 >= d { n } else { n / d } }
    export fn combine(n:u64,d:u64)->u64 { wrap_sub(n, d) ^ d & 7 | n % 16 }
    export fn checked(n:u64)->u64 { (n & 255) + 2 * 10 - 1 }
    export fn logic(n:u64,d:u64)->bool { !allowed(n,d) || n == d && d > 0 }
    export fn limits(n:u64,d:u64)->bool { n <= d && n != 0 || d < n }
    export fn bits(a:bool,b:bool)->bool { (a == b) != !b }
    export fn bounded(a:bool)->u64 {
        let k:u64 = if a { let x = 6; x } else { let x = 12; x };
        60 / k
    }
    export fn nested(a:bool, b:bool)->bool { if a { b } else { !b } }
    export fn inc(x:u64)->u64 { wrap_add(x, 1) }
    export fn nested_sat(a:u64,b:u64)->u64 {
        sat_add(sat_sub(a, b), sat_sub(b, a))
    }
`).api;
for (const x of [0n, 1n, 2n, 31n, 255n, 1023n, 1n << 63n, mask - 1n, mask]) {
  assert.equal(u64(ops.inc(x)), u64(x + 1n));
  assert.equal(ops.checked(x), (x & 255n) + 19n);
  for (const y of [0n, 1n, 2n, 9n, 1n << 63n, mask]) {
    assert.equal(u64(ops.rem(x, y)), y ? x % y : x);
    assert.equal(u64(ops.div(x, y)), y ? x / y : 0n);
    assert.equal(u64(ops.rev(x, y)), y ? x / y : x);
    assert.equal(u64(ops.combine(x, y)), u64(((x - y) ^ (y & 7n)) | (x % 16n)));
    assert.equal(
      ops.logic(x, y),
      Number(!(y !== 0n && x >= y) || (x === y && y > 0n)),
    );
    assert.equal(ops.limits(x, y), Number((x <= y && x !== 0n) || y < x));
    assert.equal(api.tick(x, y), ((x % 1024n) + (y % 32n)) % 1024n);
    assert.equal(api.offset(x, y), (y & 1023n) * 1024n + (x & 1023n));
    assert.equal(u64(api.mix(x, y)), u64((x ^ y) * 1099511628211n));
    assert.equal(u64(api.balance(x, y, 0n)), x + y > mask ? mask : x + y);
    assert.equal(u64(api.balance(x, 0n, y)), x < y ? 0n : x - y);
    assert.equal(u64(ops.nested_sat(x, y)), x < y ? y - x : x - y);
  }
}
for (const a of [0, 1, -1, 2]) {
  assert.equal(ops.bounded(a), a ? 10n : 5n);
  for (const b of [0, 1, -1, 2]) {
    assert.equal(ops.bits(a, b), Number((!!a === !!b) !== !b));
    assert.equal(ops.nested(a, b), Number(a ? !!b : !b));
  }
}

// Exercise every signed LEB128 size change, including values with bit 63
// set, two-byte indices and a module larger than one write_cells batch.
const literals = [0n, 1n, mask];
for (let shift = 6n; shift <= 62n; shift += 7n) {
  const n = 1n << shift;
  for (const delta of [-1n, 0n, 1n]) literals.push(n + delta, u64(-n + delta));
}
literals.push(1n << 63n, (1n << 63n) - 1n);
while (literals.length < 255)
  literals.push(u64(BigInt(literals.length) * 11400714819323198485n));
const names = literals.map((_, i) => "literal_" + i);
const many =
  literals.map((n, i) => `export fn ${names[i]}()->u64{${n}}\n`).join("") +
  "export fn last()->u64{literal_254()}";
const large = compile(many);
assert(large.bytes.length > 4096);
for (const [i, n] of literals.entries())
  assert.equal(u64(large.api[names[i]]()), n);
assert.equal(u64(large.api.last()), literals[254]);
reject(many + " fn extra()->u64{0}", /too many functions/);

const long = "x".repeat(256);
const body = "1" + "+1".repeat(100);
const longName = `export fn ${long}()->u64{${body}}`;
assert.equal(compile(longName.padEnd(65536, " ")).api[long](), 101n);
reject(longName.padEnd(65537, " "), /source too large 65536/);
const locals = Array.from({ length: 64 }, (_, i) => `let v${i} = ${i};`).join(
  "",
);
// Exercise branches, loop limits, result tags and handler services after
// repeated slot reuse. Outer parameters and scratch locals must survive.
const repeated = compile(`
fn step(x:u64, enabled:bool)->result { if enabled { ok(x & 255) } else { err(7) } }
fn main()->unit needs {native} {
  let bias=cell(1);
  ${`for row in range(2) {
    let limit=row+2;
    let sum=fold col in range(limit) with acc=0 {
      let result_value=run(defer(step,col),col>0);
      let weight=match result_value {ok(n){n} err(e){e}};
      wrap_add(acc,weight)
    };
    let sent=put_cell(0,wrap_add(cell(0),wrap_add(sum,bias)));
  };`.repeat(80)}
}
`, undefined, ["--runtime"]).api;
const state = new BigUint64Array(repeated.memory.buffer, 131072, 2);
state[1] = 5n;
repeated.main();
assert.deepEqual([...state], [80n * (8n + 10n + 10n), 5n]);
reject("export fn f()->u64 { if true {let a=1;}; let x=false; a }", /unknown binding/);
reject("export fn f(n:u64)->u64 { if true {let k=2;}; let k=n; 1/k }", /division by zero/);
assert.equal(compile(`export fn f()->u64{${locals}v63}`).api.f(), 63n);
reject(
  `export fn f()->u64{${locals}let overflow = 1; v63}`,
  /too many local slots/,
);
const params = Array.from({ length: 16 }, (_, i) => `v${i}:u64`).join(",");
assert.equal(
  compile(`export fn f(${params})->u64{v15}`).api.f(...literals.slice(0, 16)),
  BigInt.asIntN(64, literals[15]),
);
reject(`export fn f(${params},a:u64)->u64{1}`, /too many parameters/);
reject(
  "export fn f()->u64{" + "(".repeat(550) + "0" + ")".repeat(550) + "}",
  /nesting limit/,
);

const folds = compile(`
    export fn nested(width:u64,height:u64)->u64 {
        fold row in range(height & 15) with sum=0 {
            fold col in range(width & 15) with total=sum {
                let idx = row * 16 + col;
                wrap_add(total, idx)
            }
        }
    }
    export fn even(count:u64)->bool {
        fold i in range(count % 1024) with yes=true { !yes }
    }
    export fn boundary()->u64 {
        fold i in range(65536) with state=0 { i+1 }
    }
    export fn empty()->u64 {
        fold i in range(0) with state=42 { 0 }
    }
`).api;
assert.equal(folds.boundary(), 65536n);
assert.equal(folds.empty(), 42n);
for (let n = 0; n < 16; n++) {
  assert.equal(folds.even(BigInt(n)), Number(n % 2 === 0));
  for (let m = 0; m < 16; m++) {
    let sum = 0;
    for (let row = 0; row < n; row++)
      for (let col = 0; col < m; col++) sum += row * 16 + col;
    assert.equal(folds.nested(BigInt(m), BigInt(n)), BigInt(sum));
  }
}

for (const [source, message] of [
  ["export fn f()->u64{sat_sub(false,1)}", /argument type mismatch/],
  ["export fn f()->u64{sat_add(0)}", /wrong argument count/],
  ["export fn sat_sub()->u64{0}", /reserved function name/],
  [
    "export fn f()->u64{fold i in range(true) with n=0{n}}",
    /expected u64 range/,
  ],
  [
    "export fn f()->u64{fold i in range(65537) with n=0{n}}",
    /bounded by 65536/,
  ],
  [
    "export fn f(k:u64)->u64{fold i in range(k) with n=0{n}}",
    /bounded by 65536/,
  ],
  [
    "export fn f()->u64{fold i in range(0) with n=0{false}}",
    /fold type changed/,
  ],
  ["export fn f()->u64{fold i in range(2) with n=0{n+1}}", /addition overflow/],
  ["export fn f()->u64{fold i in range(2) with n=1{1/n}}", /division by zero/],
  [
    "export fn f()->u64{fold i in range(2) with n=0{2-i-2}}",
    /subtraction underflow/,
  ],
  ["export fn f()->u64{fold i in range(2) with n=i{n}}", /unknown binding/],
  [
    "export fn f()->u64{let v=fold i in range(2) with n=0{n};i}",
    /unknown binding/,
  ],
  ["export fn f()->u64{fold i in range(2) with i=0{i}}", /duplicate binding/],
  ["", /missing export 0/],
  ["fn hidden()->u64{1}", /missing export/],
  ["export fn x()->u64{18446744073709551616}", /integer overflow 19/],
  ["export fn x(a:u64)->u64{a+1}", /addition overflow/],
  ["export fn x(a:u64)->u64{a-1}", /subtraction underflow/],
  ["export fn x(a:u64)->u64{a*2}", /multiplication overflow/],
  ["export fn x()->u64{1/0}", /division by zero 20/],
  ["export fn x(a:u64)->u64{1%a}", /division by zero/],
  ["export fn x(a:u64)->u64{if a==0{1/a}else{0}}", /division by zero/],
  ["export fn x(a:u64)->u64{if a>0{0}else{1%a}}", /division by zero/],
  ["export fn x(a:u64)->u64{if a!=0||true{1/a}else{1}}", /division by zero/],
  [
    "export fn x(a:u64)->u64{let b=if a>0{1/a}else{0}; b/a}",
    /division by zero/,
  ],
  ["export fn x(a:bool)->u64{let b=if a{1}else{0}; 3/b}", /division by zero/],
  [
    "export fn x(a:bool)->u64{let b=if a{0}else{18446744073709551615}; b+1}",
    /addition overflow/,
  ],
  ["export fn x(a:bool)->u64{if a{let b=7;b}else{b}}", /unknown binding/],
  ["export fn x(a:u64)->u64{let a=1;a}", /duplicate binding/],
  ["export fn x()->u64{let a:bool=1;1}", /binding type mismatch/],
  ["export fn x()->u64{false}", /return type mismatch/],
  ["export fn x()->bool{true>false}", /expected u64 operands/],
  ["export fn x()->bool{1==false}", /operand type mismatch/],
  ["export fn x()->bool{!1}", /expected bool operand/],
  ["export fn x()->bool{1&&false}", /expected bool operand/],
  ["export fn x()->bool{true||1}", /operand type mismatch/],
  ["export fn x()->u64{if 1{1}else{0}}", /expected bool condition/],
  ["export fn x()->u64{if true{1}else{false}}", /branch type mismatch/],
  ["export fn x()->u64{if true{1}}", /else/],
  ["export fn x()->u64{wrap_mul(1)}", /wrong argument count/],
  ["export fn x()->u64{wrap_mul(1,true)}", /argument type mismatch/],
  ["fn h(a:u64)->u64{a} export fn x()->u64{h()}", /wrong argument count/],
  ["fn h(a:u64)->u64{a} export fn x()->u64{h(1,2)}", /wrong argument count/],
  [
    "fn h(a:u64)->u64{a} export fn x()->u64{h(false)}",
    /argument type mismatch/,
  ],
  ["fn h()->u64{1} export fn h()->u64{2}", /duplicate function/],
  ["export fn wrap_add()->u64{1}", /reserved function name/],
  ["export fn x()->u64 needs{native}{1}", /export must be pure/],
  ["export fn x()->u64{1}\0", /zero byte in source/],
  ["export fn x()->u64{1} // comment\r\n @", /fn/],
  ["export fn x()->u64{1", /\}/],
]) {
  reject(source, message);
}

console.log(
  `Verified ${modules} Wasm modules and ${rejected} rejections on ${runners.length} target(s)`,
);
