// verify.sh runs this in a temporary copy of Crude.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const { scene } = await import(pathToFileURL("site/runtime.mjs"));
const [host, guest, emulator] = process.argv.slice(2);
const native = [["./" + host]];
if (emulator) native.push([emulator, "./" + guest]);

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

function moduleFor(name, hooks, extra) {
  const sources = ["surface", "text", "png", "ui", "widgets", "list", "slider", ...extra, name];
  writeFileSync("dispatch.oil", run(["./registry", name, "--", hooks]));
  const args = [
    "--runtime", ...sources.map(file => "src/" + file + ".oil"),
    "examples/" + name + ".oil", "dispatch.oil", "site/host.oil",
  ];
  const bytes = run(["./" + host + "-wasm", ...args]);
  if (emulator) {
    const other = run([emulator, "./" + guest + "-wasm", ...args]);
    assert(bytes.equals(other), name + " Wasm generators disagree");
  }
  return new WebAssembly.Module(bytes);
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
let frames = 0, pixels = 0;

// The web host keeps one live instance. Each CLI invocation starts from setup
// and receives the entire accepted prefix, including any pending capture.
function verify(name, hooks, state, steps, extra = []) {
  const [width, height] = name === "mixdesk" ? [992, 736] : [496, 368];
  const web = scene(moduleFor(name, hooks, extra), { name, width, height });
  const prefix = [name];
  let initial, previous;
  for (const [index, [event, expected]] of steps.entries()) {
    const label = [name, "step", index, ...event].join(" ");
    if (event.length) {
      const status = expected === rejected ? 2 : expected === unchanged ? 0 : 1;
      assert.equal(web.step(event), status, label + " web status");
      if (expected === rejected) {
        // The native CLI exits on rejection. Check the offending argument,
        // then replay only the accepted events to check the live web state.
        for (const target of [["./reference"], ...native])
          run([...target, "rgb", ...prefix, ...event], prefix.length + 1);
      } else {
        prefix.push(...event);
      }
    }

    const rgb = run(["./reference", "rgb", ...prefix]);
    assert.equal(rgb.length, width * height * 3, label + " reference RGB length");
    const tree = JSON.parse(run(["./reference", "tree", ...prefix]));
    for (const target of native) {
      const backend = label + " " + target.at(-1);
      comparePixels(run([...target, "rgb", ...prefix]), rgb, width, backend);
      assert.deepEqual(JSON.parse(run([...target, "tree", ...prefix])), tree, backend);
    }
    comparePixels(rgb24(web.paint()), rgb, width, label + " Wasm");
    assert.deepEqual(web.tree(), tree, label + " Wasm tree");

    const same = expected === unchanged || expected === rejected;
    if (previous && !same) assert(!rgb.equals(previous.rgb), label + " expected an RGB change");
    if (same || expected === restored) {
      const prior = same ? previous : initial;
      comparePixels(rgb, prior.rgb, width, label);
      assert.deepEqual(tree, prior.tree, label + " " + expected + " tree");
    } else {
      assert.deepEqual(state(tree), expected, label + " state");
    }
    previous = { rgb, tree };
    initial ??= previous;
    frames++;
    pixels += width * height;
  }
  console.log(name, steps.length, "frames", width, "×", height);
}

// Crude wakes timers up to one millisecond before their deadline.
verify("tooltip", "h", tree => {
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

verify("zoompan", "pwm", tree => {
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

verify("grapheme", "t", tree => {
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
], ["utf8", "grapheme_data"]);

verify("transition", "p", tree => [
  tree.nightMillionths, tree.crossfading, tree.children[2].pressed,
], [
  [[], [0, false, false]],
  [["right"], [0, true, true]],
  [["at", 300], [500000, true, true]],
  [["left"], [500000, true, false]],
  [["at", 450], [250000, true, false]],
  [["at", 600], restored],
]);

verify("mixdesk", "p", tree => {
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
], ["hd_font", "hd"]);

console.log("Verified", frames, "trees and", pixels, "pixels against locked Oil on",
  host, ...(emulator ? [guest] : []), "and Wasm");
