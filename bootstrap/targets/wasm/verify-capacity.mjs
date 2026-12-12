// Exercise exact fits, including the last token, function and literal slots.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { join } from "node:path";

const [tmp, host, ...guest] = process.argv.slice(2);
const runners = [[host], ...(guest.length ? [guest] : [])];

function check(input, args, expected) {
  const outputs = runners.map(([program, ...prefix]) => {
    const r = spawnSync(program, [...prefix, ...args], {
      input,
      timeout: 30000,
      env: { PATH: "", LD_LIBRARY_PATH: process.env.LD_LIBRARY_PATH ?? "" },
    });
    if (r.error) throw r.error;
    const error = r.stderr.toString();
    if (expected instanceof RegExp) {
      assert.equal(r.status, 2, error || r.signal);
      assert.equal(r.stdout.length, 0);
      assert.match(error, expected);
      return error;
    }
    assert.equal(r.status, 0, error || r.signal);
    assert.equal(error, "");
    assert(WebAssembly.validate(r.stdout));
    const module = new WebAssembly.Module(r.stdout);
    const instance = new WebAssembly.Instance(module);
    assert.equal(instance.exports.probe(), expected);
    return r.stdout;
  });
  if (guest.length) assert.deepEqual(outputs[0], outputs[1]);
}

const runtime = ["--runtime"];
const base = "export fn probe()->u64{41}//";
for (const [args, capacity] of [[[], 65536], [runtime, 262144]]) {
  const full = base.padEnd(capacity, "x");
  check(full, args, 41n);
  check(full + "x", args, /source too large/);
}
const a = join(tmp, "head.oil");
const b = join(tmp, "tail.oil");
writeFileSync(a, "//".padEnd(262143 - base.length, "x"));
writeFileSync(b, base);
check("", [...runtime, a, b], 41n);
writeFileSync(b, base + "x");
check("", [...runtime, a, b], /source too large/);

// A chain can span the entire function table, even beyond the parser's
// nesting limit. Each addition needs the proof from the next declaration.
for (const [args, count] of [[[], 256], [runtime, 1024]]) {
  const chain = Array.from({ length: count - 1 }, (_, i) =>
    `${i ? "fn f" + i : "export fn probe"}()->u64{f${i + 1}()+1}\n`,
  ).join("") + `fn f${count - 1}()->u64{`;
  check(chain + "1}", args, BigInt(count));
  check(chain + "probe()}", args, /recursive call cycle/);
  check(chain + "1}\nfn extra()->u64{1}", args, /too many functions/);

  // Every input gets its own private name, even when paths repeat. The
  // final call must probe past every earlier definition in a full table.
  writeFileSync(a, "private fn helper()->u64{0}");
  writeFileSync(b, "export fn probe()->u64{helper()} private fn helper()->u64{42}");
  check("", [...args, ...Array(count - 2).fill(a), b], 42n);
}
const pool = (n) => `export fn probe()->u64{len("${"x".repeat(n)}")}`;
check(pool(65536), runtime, 65536n);
check(pool(65537), runtime, /literal pool too large/);
// Each punctuation byte consumes a token. The EOF token must still fit.
check(";".repeat(262144), runtime, /^fn 0\n$/);
console.log(`Wasm capacity boundaries verified on ${runners.length} compiler(s)`);
