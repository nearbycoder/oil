import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync as read, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "./host.mjs";

const [dir, host, emulator, guest] = process.argv.slice(2);
const root = fileURLToPath(new URL("../../", import.meta.url));
const native = [{ run: [], seed: host, generator: join(dir, "oil-wasm") }];
if (guest) native.push({ run: [emulator], seed: guest, generator: join(dir, "guest") });

function invoke([cmd, ...args], input, status = 0) {
  const result = spawnSync(cmd, args, { input, timeout: 30000 });
  if (result.error) throw result.error;
  assert.equal(result.status, status, result.stderr.toString() || String(result.signal));
  if (!status) assert.equal(result.stderr.length, 0);
  else assert.equal(result.stdout.length, 0);
  return status ? result.stderr.toString() : result.stdout;
}

function compare(source, image) {
  for (const { run, generator } of native) {
    const expected = invoke([...run, generator, "--runtime"], source);
    assert.deepEqual(Buffer.from(image), expected);
  }
}

const source = read(join(dir, "compiler.oil"));
const initial = read(join(dir, "compiler.wasm"));
compare(source, initial);
let compiler = new WebAssembly.Module(initial);
assert.deepEqual(WebAssembly.Module.imports(compiler), []);
assert.deepEqual(WebAssembly.Module.exports(compiler), [
  { name: "memory", kind: "memory" },
  { name: "main", kind: "function" },
]);
for (let stage = 1; stage <= 2; stage++) {
  const next = compile(compiler, source);
  assert.deepEqual(Buffer.from(next), initial, `compiler generation ${stage}`);
  compiler = new WebAssembly.Module(next);
}

// Check whole module bytes against the standalone generators, then compare
// the observable behavior against independent native program backends.
const programs = [
  "tests/portable/records", "tests/portable/typed", "tests/portable/wide",
  "tests/portable/flow", "targets/wasm/output", "targets/wasm/event",
];
for (const name of programs) {
  const path = join(root, name + ".oil");
  const input = read(path);
  const bytes = compile(compiler, input);
  compare(input, bytes);
  const output = [];
  const app = new WebAssembly.Instance(new WebAssembly.Module(bytes), {
    oil: { emit_byte: (b) => output.push(b) },
  });
  app.exports.main();
  if (name.endsWith("/event")) assert.deepEqual(output, [0, 255]);
  for (const [i, { run, seed }] of native.entries()) {
    const target = join(dir, name.split("/").at(-1) + i);
    invoke([...run, seed, "build", path, "-o", target]);
    assert.deepEqual(Buffer.from(output), invoke([...run, target]), name);
  }
}

const limit = 262144;
const full = Buffer.from("export fn probe()->u64{41}//".padEnd(limit, "x"));
const image = compile(compiler, full);
compare(full, image);
assert.equal(new WebAssembly.Instance(new WebAssembly.Module(image)).exports.probe(), 41n);
assert.throws(() => compile(compiler, new Uint8Array(limit + 1)), RangeError);
const invalid = [
  "fn main()->unit{print(42)}",
  "fn main()->unit{}//\0",
  "fn main()->unit{} fn f()->u64{f()}",
  "export fn divide(n:u64)->u64{42/n}",
  'export fn test()->u64{len("' + "x".repeat(65537) + '")}',
];
for (const text of invalid) {
  const input = Buffer.from(text);
  for (const { run, generator } of native) {
    const error = invoke([...run, generator, "--runtime"], input, 2);
    assert.throws(() => compile(compiler, input), (e) =>
      e instanceof SyntaxError && e.message + "\n" === error && Number.isInteger(e.offset));
  }
}

// Direct callers can bypass the JS length and byte checks.
for (const [length, first] of [[262145n, 1n], [1n, 256n]]) {
  const { memory, main } = new WebAssembly.Instance(compiler).exports;
  const cells = new DataView(memory.buffer, 131072);
  cells.setBigUint64(0, length, true);
  cells.setBigUint64(80000, first, true);
  assert.throws(main, WebAssembly.RuntimeError);
  assert.equal(cells.getBigUint64(101 * 8, true), 0n);
  assert(cells.getBigUint64(102 * 8, true) > 0n);
}
assert.deepEqual(Buffer.from(compile(compiler, source)), initial);

const cli = [process.execPath, fileURLToPath(new URL("cli.mjs", import.meta.url)), join(dir, "compiler.wasm")];
const bad = join(dir, "bad.oil");
const dest = join(dir, "rebuild.wasm");
writeFileSync(bad, invalid[0]);
assert.match(invoke([...cli, bad, "-o", dest], undefined, 2), /missing effect/);
assert(!existsSync(dest));
invoke([...cli, join(dir, "compiler.oil"), "-o", dest]);
invoke([...cli, join(root, "targets/wasm/output.oil"), "-o", dest], undefined, 2);
assert.deepEqual(read(dest), initial);
console.log(`Verified two Wasm compiler rebuilds, ${programs.length} programs, diagnostics and limits against ${native.length} native target(s)`);
