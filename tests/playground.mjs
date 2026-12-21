import { createEngine } from "../site/engine.mjs";
import { cutControl } from "../site/cut.mjs";
import { surfaceControl } from "../site/surface.mjs";
import { easingControl } from "../site/easing.mjs";
import { cameraRequest } from "../site/float32.mjs";
import { highlight } from "../site/view.mjs";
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
import { samples, cut, camera, surface, easing } from "../site/samples.mjs";
const library = await readFile(new URL("../lib/float32.oil", import.meta.url), "utf8");
const runCamera = (source, action = "eval") => cameraRequest(invoke, { source, action }, () => library);
for (const [label, , source] of samples) {
  const result = label === easing[0] ? await runCamera(source) : invoke({ source, action: "eval" });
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

const material = await readFile(new URL("../examples/surface.oil", import.meta.url), "utf8");
assert.deepEqual(nativeLookup(surface[2]), nativeLookup(material));
assert.deepEqual(invoke({source: surface[2]}).records, invoke({source: material}).records);
const marked = highlight(surface[2]);
for (const type of ["Surface", "u8", "u16", "bool", "bytes"]) {
  assert.ok(marked.includes(`<span class="ty">${type}</span>`), type);
}
const buttons = ["blue", "chrome", "other"].map(value => ({
  value, setAttribute(name, state) { this[name] = String(state); },
}));
$("surface-control").querySelectorAll = () => buttons;
$("surface-color").style = {};
function runSurface() {
  result = invoke({ source: $("source").value, action: "eval" });
  syncSurface(surface, result);
}
const syncSurface = surfaceControl($, runSurface);
$("source").oninput = () => syncSurface(surface, null);
$("source").value = surface[2];
runSurface();
assert.equal($("surface-control").hidden, false);
assert.equal(buttons[0]["aria-pressed"], "true");
assert.equal($("surface-hex").textContent, "#18508F");
const lookup = result.definitions.find(d => d.name === "surface");
assert.equal(lookup.nativeExport, true);
assert.equal(lookup.returns, "Surface");
for (const [button, color, red, green, blue, roughness, metallic] of [
  [buttons[1], "#F2F5FA", 242, 245, 250, 25, true],
  [buttons[2], "#808080", 128, 128, 128, 500, false],
  [buttons[0], "#18508F", 24, 80, 143, 260, true],
]) {
  button.onclick();
  assert.deepEqual(JSON.parse(result.output), {red, green, blue, roughness, metallic});
  assert.equal($("surface-color").style.backgroundColor, color);
  assert.ok($("surface-finish").textContent.includes((roughness / 1000).toFixed(3)));
  assert.deepEqual(buttons.filter(b => b["aria-pressed"] === "true"), [button]);
}
// Keep hand-edited lookup code and clear the swatch on stale or invalid results.
$("source").value = invoke({source: surface[2], action: "format"}).output
  .replace("24, 80, 143", "255, 0, 0");
$("source").oninput();
assert.equal($("surface-color").style.backgroundColor, "");
buttons[0].onclick();
assert.equal($("surface-hex").textContent, "#FF0000");
$("source").value = $("source").value.replace("260, true", "1001, true");
runSurface();
assert.equal(result.ok, false);
assert.equal($("surface-color").style.backgroundColor, "");
$("source").value = 'fn demo() -> bytes { "test" }';
runSurface();
assert.ok(buttons.every(b => b.disabled));
assert.equal($("surface-color").style.backgroundColor, "");
syncSurface(camera, null);
assert.equal($("surface-control").hidden, true);

// The editor uses the real module and export. Its control only converts
// between the human-readable slider and decimal binary32 bit patterns.
const cameraFile = await readFile(new URL("../lib/camera.oil", import.meta.url), "utf8");
assert.ok(cameraFile.includes(easing[2].slice(easing[2].indexOf("export fn camera_ease"))));
assert.ok(highlight(easing[2]).startsWith('<span class="kw">use</span>'));
const time = Object.assign($("ease-time"), {
  setAttribute: slider.setAttribute,
  removeAttribute: slider.removeAttribute,
});
$("ease-travel").style = {};
async function runEasing() {
  result = await runCamera($("source").value);
  syncEasing(easing, result);
}
const syncEasing = easingControl($, runEasing);
$("source").oninput = () => syncEasing(easing, null);
$("source").value = easing[2];
await runEasing();
assert.equal($("ease-files").hidden, false);
assert.equal($("ease-control").hidden, false);
assert.equal($("ease-percent").textContent, "25%");
assert.equal(time["aria-valuetext"], "25% of the shot");
assert.equal($("ease-travel").style.width, "15.625%");
assert.equal(result.definitions.find(d => d.name === "demo").byte, easing[2].indexOf("demo"));
const imported = result.definitions.find(d => d.name === "f32_sign_bit");
assert.equal(imported.file, "float32.oil");
assert.equal(imported.byte, library.indexOf("f32_sign_bit"));
for (const [percent, input, output, position] of [
  [0, 0, 0, 0],
  [25, 1048576000, 1042284544, 0.15625],
  [50, 1056964608, 1056964608, 0.5],
  [75, 1061158912, 1062731776, 0.84375],
  [100, 1065353216, 1065353216, 1],
]) {
  result = null;
  time.value = String(percent);
  time.oninput();
  assert.equal(result, null);
  assert.equal($("ease-value").textContent, "—");
  assert.ok($("source").value.includes("camera_ease(" + input + ")"));
  await time.onchange();
  assert.equal(result.output, String(output));
  assert.equal($("ease-value").textContent, position);
}
const edited = easing[2].replace("let square = f32_native_mul(bits, bits);", "let square=bits;");
const formatted = (await runCamera(edited, "format")).output;
assert.ok(formatted.startsWith("use float32;\n"));
assert.ok(formatted.includes("let square = bits;"));
assert.ok(!formatted.includes("fn f32_native_mul"));
$("source").value = formatted;
time.value = "25";
time.oninput();
await time.onchange();
assert.equal($("ease-value").textContent, 0.625);
const invalid = "// 油\n" + easing[2].replace("1048576000", "false");
$("source").value = invalid;
await runEasing();
assert.equal(time.disabled, true);
assert.equal($("ease-value").textContent, "—");
const error = result.diagnostics[0];
assert.equal(error.line, 6);
assert.equal(error.column, 17);
assert.equal(error.byte, Buffer.byteLength(invalid.slice(0, invalid.indexOf("false"))));
const partial = easing[2].trimEnd().slice(0, -1) + "// 🎥";
const eof = (await runCamera(partial)).diagnostics[0];
assert.equal(eof.byte, Buffer.byteLength(partial));
assert.equal(eof.column, 5);
const custom = await runCamera("use float32;\nrecord Frame(index: u32);\nfn demo() -> u32 { F32_ONE }");
assert.deepEqual(custom.records[0], { name: "Frame", fields: [{ name: "index", type: "u32" }] });
$("source").value = "fn demo() -> u64 { 42 }";
await runEasing();
assert.equal(result.output, "42");
assert.equal($("ease-value").textContent, "—");
for (const source of ["use other;\n" + easing[2], easing[2].replace("use float32;", "")]) {
  const report = await cameraRequest(invoke, { source, action: "eval" }, () => assert.fail("unexpected import"));
  assert.equal(report.ok, false);
}
syncEasing(surface);
assert.equal($("ease-control").hidden, true);
assert.equal($("ease-files").hidden, true);
