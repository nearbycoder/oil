// One Crude Pages entry per worker. Keep both web instances live for a
// sequence. Each native call replays the same prefix from a fresh setup.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {pathToFileURL} from "node:url";
import {inflateSync} from "node:zlib";

const [release, candidate, name] = process.argv.slice(2);
const {scene, steps} = await import(pathToFileURL(release + "-pages/runtime.mjs"));
const entry = root => JSON.parse(readFileSync(root + "-pages/catalog.json")).find(e => e.name === name);
const {revision, ...info} = entry(release);
const {revision: other, ...current} = entry(candidate);
assert.deepEqual(current, info);
const {width, height, pixelRatio} = info;
const standalone = ["console", "list", "slider"].includes(name);
const driver = standalone ? name : "gallery";
const native = [[candidate + "/" + driver]];
if (process.env.QEMU_AARCH64) native.push([process.env.QEMU_AARCH64, candidate + "/arm-" + driver]);
const modules = [release, candidate].map(root =>
  new WebAssembly.Module(readFileSync(root + "-pages/modules/" + name + ".wasm")));
const digest = bytes => createHash("sha256").update(bytes).digest("hex");

function run([program, ...args], mode, prefix) {
  const {error, status, stdout, stderr} = spawnSync(program, [...args, mode, ...prefix],
    {timeout: 60000, maxBuffer: 8 << 20});
  if (error) throw error;
  assert.equal(status, 0, program + " " + mode + " " + stderr);
  assert.equal(stderr.length, 0, stderr.toString());
  return stdout;
}

// The switches demo only exposes PNG. Crude emits one unfiltered RGB
// scanline per row, in one IDAT, as checked by its Pages builder.
function rgb(png) {
  assert.equal(png.readUInt32BE(16), width);
  assert.equal(png.readUInt32BE(20), height);
  assert.equal(png.toString("ascii", 37, 41), "IDAT");
  const rows = inflateSync(png.subarray(41, 41 + png.readUInt32BE(33)));
  const stride = width * 3 + 1;
  assert.equal(rows.length, stride * height);
  for (let i = 0; i < height; ++i) {
    assert.equal(rows[i * stride], 0);
    rows.copyWithin(i * (stride - 1), i * stride + 1, (i + 1) * stride);
  }
  return rows.subarray(0, width * height * 3);
}

function paint(model) {
  const rgba = model.paint();
  const result = Buffer.allocUnsafe(width * height * 3);
  assert.equal(rgba.length, width * height * 4);
  for (let i = 0, j = 0; i < rgba.length; i += 4) {
    result[j++] = rgba[i];
    result[j++] = rgba[i + 1];
    result[j++] = rgba[i + 2];
    if (rgba[i + 3] !== 255) throw Error("non-opaque pixel at " + i / 4);
  }
  return result;
}

function compare(actual, expected, stride) {
  assert.equal(actual.length, expected.length);
  if (actual.equals(expected)) return;
  const i = actual.findIndex((v, j) => v !== expected[j]);
  const pixel = Math.floor(i / 3);
  assert.equal(actual[i], expected[i],
    "pixel (" + pixel % stride + ", " + Math.floor(pixel / stride) + ") channel " + "RGB"[i % 3]);
}

const treeMode = name === "slider" ? "a11y" : "tree";
const pixels = (command, prefix) => name === "console" ? rgb(run(command, "png", prefix)) :
  run(command, standalone ? "rgb" : "rgb2x", prefix);
const locked = [release + "/" + driver];
const sequences = [{title: "replay", tokens: info.replay}, ...info.tours];
for (const {title, tokens} of sequences) {
  assert(tokens.length > 0);
  const [before, after] = modules.map(module => scene(module, info));
  const prefix = standalone ? [] : [name];
  for (const [step, input] of [[], ...steps(tokens)].entries()) {
    const checkpoint = {name, title, step, input};
    let backend = "Wasm status";
    try {
      if (step) {
        checkpoint.status = before.step(input);
        assert([0, 1].includes(checkpoint.status), "release rejected recorded input");
        assert.equal(after.step(input), checkpoint.status);
        prefix.push(...input);
      }
      backend = "release Linux x64";
      const frame = pixels(locked, prefix);
      assert.equal(frame.length, width * height * 3);
      const tree = JSON.parse(run(locked, treeMode, prefix));
      const logical = !standalone && pixelRatio === 2 && run(locked, "rgb", prefix);
      if (logical) {
        assert.equal(logical.length, width * height * 3 / 4);
        checkpoint.logicalRgb = digest(logical);
      }
      for (const command of native) {
        backend = command.length === 1 ? "candidate Linux x64" : "candidate Linux ARM64";
        compare(pixels(command, prefix), frame, width);
        assert.deepEqual(JSON.parse(run(command, treeMode, prefix)), tree);
        if (logical) compare(run(command, "rgb", prefix), logical, width / 2);
      }
      for (const [label, model] of [["release Wasm", before], ["candidate Wasm", after]]) {
        backend = label;
        compare(paint(model), frame, width);
        assert.deepEqual(model.tree(), tree);
      }
      console.log(JSON.stringify({...checkpoint, rgb: digest(frame), tree: digest(JSON.stringify(tree))}));
    } catch (error) {
      console.error(JSON.stringify({...checkpoint, backend, prefix}));
      throw error;
    }
  }
}
