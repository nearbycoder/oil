import { createEngine } from "../site/engine.mjs";
import { cutControl } from "../site/cut.mjs";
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
import { samples, cut, camera } from "../site/samples.mjs";
for (const [label, , source] of samples) {
  const result = invoke({ source, action: "eval" });
  if (label === "Bounds error")
    assert.equal(result.diagnostics[0].code, "E042");
  else assert.equal(result.ok, true, JSON.stringify(result));
}
assert.equal(
  invoke({
    source: 'fn demo()->u64{byte_or("a",4294967296,77)}',
    action: "eval",
  }).output,
  "77",
);
const stats = samples.find((row) => row[0] === "Records")[2];
const data = invoke({ source: stats, action: "eval" });
assert.equal(data.definitions[0].returns, "Stats");
assert.equal(data.records[0].fields[1].name, "total");
assert.deepEqual(JSON.parse(data.output), { count: 3, total: 294 });
assert.equal(
  invoke({ source: stats.replace("total: u64", "total: bool") }).ok,
  false,
);
// Exercise the same exports as the native example. The playground adds an
// editable CUT constant and demo() entry point in place of the CLI tests.
const exported = (source) =>
  invoke({ source, action: "format" }).output.match(/^export fn .*?^}/gms);
const example = await readFile(new URL("../examples/cut.oil", import.meta.url), "utf8");
assert.deepEqual(exported(cut[2]), exported(example));
const nativeLookup = (source) =>
  invoke({ source, action: "format" }).output.match(/^export native fn .*?^}/gms);
assert.deepEqual(nativeLookup(camera[2]), nativeLookup(example));
for (const [name, value] of [["chase", "1"], ["wheel", "2"], ["wheel\\u0000", "0"]]) {
  const source = camera[2].replace('camera_id("chase")', `camera_id("${name}")`);
  const report = invoke({ source, action: "eval" });
  assert.equal(report.output, value);
  assert.equal(report.definitions[0].nativeExport, true);
}
// Exercise the control through the same change events as the browser. Only
// committing a drag should run the program, even on an invalid endpoint.
const elements = new Map();
function $(id) {
  if (!elements.has(id)) elements.set(id, {});
  return elements.get(id);
}
const slider = Object.assign($("cut-frame"), {
  min: "96", max: "228",
  style: { setProperty(name, value) { this[name] = value; } },
  setAttribute(name, value) { this[name] = value; },
  removeAttribute(name) { delete this[name]; },
});
let result;
const syncCut = cutControl($, () => {
  result = invoke({ source: $("source").value, action: "eval" });
});
$("source").oninput = () => syncCut(cut);
$("source").value = cut[2];
syncCut(cut);
assert.equal($("cut-control").hidden, false);
assert.equal(slider.value, 201);
assert.equal(slider["aria-valuetext"], "Frame 201, chase 105 frames, wheel 27 frames");
for (const next of [96, 97, 186, 201, 227, 228]) {
  result = null;
  slider.value = String(next);
  slider.oninput();
  assert.equal(result, null);
  assert.equal($("chase-frames").textContent, (next - 96) + "f");
  assert.equal($("wheel-frames").textContent, (228 - next) + "f");
  slider.onchange();
  assert.deepEqual(result.definitions.filter(d => d.export).map(d => d.name),
    ["valid_cut", "dirty_frames"]);
  assert.equal(result.output, next === 96 || next === 228 ? "0" : "132");
}
$("source").value = invoke({ source: cut[2], action: "format" }).output
  .replace("end - first", "42");
$("source").oninput();
slider.value = "201";
slider.oninput();
slider.onchange();
assert.equal(result.output, "42");
for (const value of ["const CUT: u64 = 229;", "fn demo() -> u64 { 0 }"]) {
  $("source").value = value;
  $("source").oninput();
  assert.equal(slider.disabled, true);
  assert.equal(slider["aria-valuetext"], undefined);
}
$("source").value = cut[2];
syncCut(cut);
assert.equal(slider.disabled, false);
syncCut(samples[0]);
assert.equal($("cut-control").hidden, true);
