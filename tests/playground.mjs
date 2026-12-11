import { createEngine } from "../site/engine.mjs";
import { readFile } from "node:fs/promises";
import assert from "node:assert/strict";
const invoke = await createEngine(
  await readFile(
    process.argv[2] || "target/wasm32-unknown-unknown/release/oil_lang.wasm",
  ),
);
const source = "fn demo()->u64{6*7}";
assert.equal(invoke({ source, action: "eval" }).output, "42");
assert.equal(invoke({ source }).reused, 1);
assert.match(invoke({ source, action: "format" }).output, /6 \* 7/);
assert.equal(
  invoke({ source: "fn demo()->u64{1/0}" }).diagnostics[0].code,
  "E041",
);
assert.equal(
  invoke({ source: 'fn demo()->bytes{"油"}', action: "eval" }).output,
  "油",
);
assert.throws(() => invoke({ source: " ".repeat(131073) }), /128 KiB/);
import { samples } from "../site/samples.mjs";
for (const [label, , source] of samples) {
  const result = invoke({ source, action: "eval" });
  if (label === "Bounds error")
    assert.equal(result.diagnostics[0].code, "E042");
  else assert.equal(result.ok, true, JSON.stringify(result));
}
assert.equal(invoke({source:'fn demo()->u64{byte_or("a",4294967296,77)}',action:"eval"}).output,"77");
