// verify.sh runs this in a temporary copy of Crude.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const { scene, steps } = await import(pathToFileURL("original/site/runtime.mjs"));
const [host, guest, emulator] = process.argv.slice(2);
const catalog = JSON.parse(readFileSync("original/pages/catalog.json"));

function run([program, ...args], rejectAt) {
  const { error, status, stdout, stderr } = spawnSync(program, args, {
    timeout: 30000,
    maxBuffer: 4 * 1024 * 1024,
  });
  if (error) throw error;
  const label = [program, ...args].join(" ");
  assert.equal(status, rejectAt === undefined ? 0 : 2, label + "\n" + stderr);
  if (rejectAt !== undefined) {
    assert.equal(stdout.length, 0, label);
    assert.equal(stderr.toString(), `scene action rejected at argument ${rejectAt}\n`, label);
  } else {
    assert.equal(stderr.length, 0, label + "\n" + stderr);
  }
  return stdout;
}

// Match the Crude web bundles, using this worktree's registry and libraries.
function moduleFor(root, { name, hooks, hidpi, pixelRatio }) {
  const controls = ["ui", "widgets", "list", "slider"];
  const hd = ["hd_font", "hd"];
  // New catalogs distinguish the logical drawing surface from its
  // backing pixels. Earlier Crude snapshots used a single scale.
  const sources = pixelRatio === 2 ? [...hd, ...controls] : pixelRatio === 1 ?
    ["surface", "text", ...controls, ...hd] : ["surface", "text", "png", ...controls];
  if (["grapheme", "richtext", "diffview"].includes(name)) sources.push("utf8");
  if (["grapheme", "richtext"].includes(name)) sources.push("grapheme_data");
  if (name === "richtext") sources.push("grapheme");
  if (["sidebar", "numberfield"].includes(name)) sources.push("editor");
  if (!pixelRatio && hidpi) sources.push(...hd);
  const files = sources.map(file => root + "/src/" + file + ".oil");
  if (pixelRatio === 2) files.unshift(root + "/web-grid.oil");
  if (["precision", "rangepair"].includes(name)) {
    const fixed = process.env.OIL_HOME + "/bootstrap/lib/fixed/";
    files.push(fixed + "fixed.oil", fixed + "decimal.oil");
  }
  let dispatch = run(["./registry", name, "--", hooks]).toString();
  if (name === "material")
    dispatch = dispatch.replace("material_scene_paint()", "material_render(cell(64) != 0)");
  writeFileSync("dispatch.oil", dispatch);
  const args = [
    "--runtime", ...files, root + "/src/" + name + ".oil",
    root + "/examples/" + name + ".oil", "dispatch.oil", root + "/site/host.oil",
  ];
  const bytes = run(["./" + host + "-wasm", ...args]);
  if (emulator) {
    const other = run([emulator, "./" + guest + "-wasm", ...args]);
    assert(bytes.equals(other), name + " Wasm generators disagree");
  }
  return new WebAssembly.Module(bytes);
}

function buildScene(root, info) {
  const native = [[root + "/" + host]];
  if (emulator) native.push([emulator, root + "/" + guest]);
  const bytes = readFileSync(root + "/pages/modules/" + info.name + ".wasm");
  return {
    info, native, reference: root + "/reference",
    locked: new WebAssembly.Module(bytes),
    candidate: moduleFor(root, info),
  };
}

function rgb24(rgba) {
  const rgb = Buffer.alloc(rgba.length / 4 * 3);
  for (let i = 0, j = 0; i < rgba.length; i += 4) {
    assert.equal(rgba[i + 3], 255, "expected opaque pixels");
    rgb[j++] = rgba[i];
    rgb[j++] = rgba[i + 1];
    rgb[j++] = rgba[i + 2];
  }
  return rgb;
}

function comparePixels(actual, expected, width, label) {
  assert.equal(actual.length, expected.length, label + " RGB length");
  if (actual.equals(expected)) return;
  const i = actual.findIndex((byte, index) => byte !== expected[index]);
  const pixel = Math.floor(i / 3);
  const x = pixel % width, y = Math.floor(pixel / width);
  assert.equal(actual[i], expected[i], `${label} at (${x}, ${y}) channel ${"RGB"[i % 3]}`);
}

const unchanged = "unchanged";
const restored = "restored";
const rejected = "rejected";
let frames = 0, pixels = 0, eventCount = 0;

// Keep both web instances alive for the sequence. Each native invocation
// replays the accepted prefix from setup, including any pending capture.
function replay({ info, native, reference, locked, candidate }, title, inputs, state) {
  const { name, width, height } = info;
  const oracle = scene(locked, info);
  const web = scene(candidate, info);
  const prefix = [name];
  const mode = info.pixelRatio ? "rgb2x" : "rgb";
  const history = [];
  for (const [index, [event, expected]] of inputs.entries()) {
    const label = [name, title, "step", index, ...event].join(" ");
    let status;
    if (event.length) {
      eventCount++;
      status = oracle.step(event);
      if (expected === undefined) {
        // Recorded events must succeed, including accepted no-ops.
        assert(status === 0 || status === 1, label + " rejected by locked Wasm");
      } else {
        const wanted = expected === rejected ? 2 : expected === unchanged ? 0 : 1;
        assert.equal(status, wanted, label + " locked Wasm status");
      }
      assert.equal(web.step(event), status, label + " web status");
      if (expected === rejected) {
        // The native CLI exits on rejection. Check the offending argument,
        // then replay only the accepted events to check the live web state.
        for (const target of [[reference], ...native])
          run([...target, mode, ...prefix, ...event], prefix.length + 1);
      } else {
        prefix.push(...event);
      }
    }

    const rgb = run([reference, mode, ...prefix]);
    assert.equal(rgb.length, width * height * 3, label + " reference RGB length");
    const tree = JSON.parse(run([reference, "tree", ...prefix]));
    for (const target of native) {
      const backend = label + " " + target.at(-1);
      comparePixels(run([...target, mode, ...prefix]), rgb, width, backend);
      assert.deepEqual(JSON.parse(run([...target, "tree", ...prefix])), tree, backend);
    }
    for (const [backend, model] of [["locked Wasm", oracle], ["Wasm", web]]) {
      comparePixels(rgb24(model.paint()), rgb, width, label + " " + backend);
      assert.deepEqual(model.tree(), tree, label + " " + backend + " tree");
    }
    if (state) {
      const same = expected === unchanged || expected === rejected;
      if (index && !same) assert(!rgb.equals(history.at(-1).rgb), label + " expected an RGB change");
      if (same || expected === restored) {
        const prior = same ? history.at(-1) : history[0];
        comparePixels(rgb, prior.rgb, width, label);
        assert.deepEqual(tree, prior.tree, label + " " + expected + " tree");
      } else {
        assert.deepEqual(state(tree), expected, label + " state");
      }
    }
    history.push({ rgb, tree, status });
    frames++;
    pixels += width * height;
  }
  return history;
}

const focused = new Map();
function verify(name, state, inputs) {
  focused.set(name, { state, inputs });
}

// Crude wakes timers up to one millisecond before their deadline.
verify("tooltip", tree => {
  const pier = tree.children[2];
  return [pier.phase, pier.expanded, pier.dueMs];
}, [
  [[], ["closed", false, undefined]],
  [["move", 360, 292], ["opening", false, 300]],
  [["at", 298], unchanged],
  [["at", 299], ["open", true, undefined]],
  [["pointer-leave"], ["closing", true, 499]],
  [["at", 497], unchanged],
  [["at", 498], restored],
]);

verify("zoompan", tree => {
  const chart = tree.children[0];
  return [chart.scale, ...chart.pan];
}, [
  [[], [0.5, 0, 0]],
  [["1"], [1, 0, 0]],
  [["wheel", 0, 0, 3, 4], rejected],
  [["wheel", 168, 133, -16.25, 12.5], [1, -16.25, 12.5]],
  [["magnify", 168, 133, 0.25], [1.25, -0.3125, 23.875]],
  [["ctrl+wheel", 168, 133, -16.25, 12.5], [1.416435, 10.297731, 31.447793]],
  [["home"], restored],
]);

verify("grapheme", tree => {
  const text = tree.children[0];
  return [text.graphemeCount, ...text.selection];
}, [
  [[], [7, 20, 35]],
  [["ctrl+a"], [7, 0, 35]],
  [["paste", "e\u0301🇯🇵👩🏽‍💻"], [3, 26, 26]],
  [["paste", "x".repeat(128)], rejected],
  [["shift+left"], [3, 11, 26]],
  [["backspace"], [2, 11, 11]],
  [["left"], [2, 3, 3]],
  [["delete"], [1, 3, 3]],
  [["reset"], restored],
]);

verify("transition", tree => [
  tree.nightMillionths, tree.crossfading, tree.children[2].pressed,
], [
  [[], [0, false, false]],
  [["right"], [0, true, true]],
  [["at", 300], [500000, true, true]],
  [["left"], [500000, true, false]],
  [["at", 450], [250000, true, false]],
  [["at", 600], restored],
]);

verify("mixdesk", tree => {
  const snare = tree.children[4];
  return [tree.capture, snare.children[3].value, snare.open, tree.children[1].value];
}, [
  [[], [0, -8, true, 84000]],
  [["grab", 216, 434], [1, -8, true, 84000]],
  [["move", 216, 466], [1, -12, true, 84000]],
  [["up"], rejected],
  [["escape"], restored],
  [["grab", 216, 434], [1, -8, true, 84000]],
  [["move", 216, 466], [1, -12, true, 84000]],
  [["release", 216, 480], [0, -16, true, 84000]],
  [["tap", 192, 270], [0, -16, false, 84000]],
  [["at", 160], [0, -16, false, 84160]],
]);

// Prove that each edit took effect. Compare the same input prefixes on the
// two locked builds after checking all backends against their own version.
const edits = {
  forms: {
    title: "replay",
    extra: [["at", 449], ["at", 450]],
    check(before, after) {
      const validation = frames => frames.slice(-3).map(({ tree, status }) =>
        [status, tree.pending, tree.children[0].children[1]?.name]);
      const error = "Name is taken";
      assert.deepEqual(validation(before), [[1, 0, error], [0, 0, error], [0, 0, error]]);
      assert.deepEqual(validation(after), [[0, 1, undefined], [0, 1, undefined], [1, 0, error]]);
      assert(!before.at(-3).rgb.equals(after.at(-3).rgb), "forms should still be checking at 400 ms");
      assert.deepEqual(before.at(-1).tree, after.at(-1).tree);
      comparePixels(before.at(-1).rgb, after.at(-1).rgb, 496, "forms at 450 ms");
    },
  },
  precision: {
    title: "replay",
    check(before, after) {
      const tune = frames => frames.at(-1).tree.children[1].range;
      assert.deepEqual(tune(before), [3, -12, 12, 0.25]);
      assert.deepEqual(tune(after), [3.125, -12, 12, 0.125]);
      assert(!before.at(-1).rgb.equals(after.at(-1).rgb), "precision should paint a different pitch");
    },
  },
  nodegraph: {
    title: "replay",
    extra: [["left"], ["up"], ["ctrl+z"], ["ctrl+shift+z"]],
    check(before, after) {
      for (const [sequence, n] of [[before, 16], [after, 12]]) {
        const graph = sequence.at(-1).tree.children.at(-1);
        assert.deepEqual(graph.history.slice(-4).map(m => m.delta), [[n, 0], [0, n], [-n, 0], [0, -n]]);
        assert.deepEqual(sequence.at(-1).tree, sequence.at(-3).tree, "nodegraph redo");
        comparePixels(sequence.at(-1).rgb, sequence.at(-3).rgb, 496, "nodegraph redo");
      }
      assert(!before.at(-2).rgb.equals(after.at(-2).rgb), "nodegraph undo should move by a different distance");
    },
  },
  planner: {
    title: "Reschedule",
    check(before, after) {
      assert.deepEqual(before.map(f => f.tree.day), ["Wed", "Wed", "Thu", "Thu"]);
      assert.equal(before.at(-1).tree.status, "Saved");
      for (const [i, { tree, rgb }] of before.entries()) {
        assert.deepEqual(after[i].tree, tree, "planner color changed the tree");
        // Sample the selected day's circle as the booking moves to Thursday.
        const x = tree.day === "Wed" ? 562 : 734;
        const offset = (105 * 992 + x) * 3;
        assert.deepEqual([...rgb.subarray(offset, offset + 3)], [91, 73, 213]);
        assert.deepEqual([...after[i].rgb.subarray(offset, offset + 3)], [36, 127, 99]);
      }
    },
  },
};

const names = readFileSync("original/examples/scenes.txt", "utf8").trim().split(/\s+/);
for (const name of [...focused.keys(), ...Object.keys(edits)])
  assert(names.includes(name), "Missing Crude scene " + name);
let tours = 0, changed = 0;
for (const name of names) {
  const start = frames;
  const info = catalog.find(entry => entry.name === name);
  assert(info, "Missing catalog entry for " + name);
  const original = buildScene("original", info);
  const test = focused.get(name);
  if (test) replay(original, "focused", test.inputs, test.state);
  const edit = edits[name];
  for (const { title, tokens } of [{ title: "replay", tokens: info.replay }, ...info.tours]) {
    assert(tokens.length > 0, name + " empty " + title);
    const events = [[], ...steps(tokens)];
    if (edit?.title === title && edit.extra) events.push(...edit.extra);
    const inputs = events.map(event => [event]);
    const before = replay(original, title, inputs);
    if (edit?.title === title) {
      const after = replay(buildScene("edited", info), "edited " + title, inputs);
      edit.check(before, after);
      changed++;
    }
  }
  tours += info.tours.length;
  console.log(name, frames - start, "frames", info.width, "×", info.height);
}
assert.equal(changed, Object.keys(edits).length, "Missing edited replay");
console.log(names.length, "scene replays,", tours, "walkthroughs,", focused.size,
  "focused cases,", changed, "edited replays,", eventCount, "events");
console.log("Verified", frames, "trees and", pixels, "pixels on",
  host, ...(emulator ? [guest] : []), "and Wasm against locked native and Wasm outputs");
