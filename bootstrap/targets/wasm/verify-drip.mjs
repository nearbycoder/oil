import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

export function dripTests(compile, native, framePath) {
  const framesSource = ["drip.oil", "drip-view.oil", "drip-main.oil"]
    .map((file) => readFileSync(file, "utf8"))
    .join("\n");
  const view = compile(framesSource).api;
  const input = new BigUint64Array(view.memory.buffer, 131072, 9);
  const frame = Buffer.from(view.memory.buffer, 33685504, 128 * 96 * 4);
  const rendered = [];
  for (let i = 0; i < 48; i++) {
    input[0] = i < 35 ? 0n : 2n;
    view.main();
    if (i === 0 || i === 32 || i === 47) rendered.push(Buffer.from(frame));
  }
  assert.deepEqual(Buffer.concat(rendered), readFileSync(framePath));
  assert.notDeepEqual(rendered[0], rendered[1]);
  assert.notDeepEqual(rendered[1], rendered[2]);
  assert.equal(
    frame.filter((_, i) => i % 4 === 3).every((alpha) => alpha === 255),
    true,
  );

  const source = readFileSync("drip.oil", "utf8");
  const { api } = compile(source + "\nfn main()->unit needs{native}{step()}");
  const state = new BigUint64Array(api.memory.buffer, 131072, 9);
  const step = (keys = 0n) => {
    state[0] = keys;
    api.main();
  };
  assert.equal(api.move_catcher(12n, 1n), 12n);
  assert.equal(api.move_catcher(115n, 2n), 115n);
  assert.equal(api.move_catcher(55n, 3n), 55n);
  assert.equal(api.caught(64n, 54n), 1);
  assert.equal(api.caught(64n, 75n), 0);
  assert.equal(api.caught(64n, -1n), 0);
  const spawns = new Set();
  for (let i = 0n; i < 112n; i++) spawns.add(api.spawn(i));
  assert.equal(spawns.size, 112);
  assert.equal(api.spawn(0n), api.spawn(112n));
  // Compare all eight model fields after every input on a native replay.
  const frames = readFileSync(native, "utf8").trim().split("\n").map(BigInt);
  assert.equal(frames.length, 240 * 8);
  for (let i = 0; i < 240; i++) {
    step(i < 60 ? 0n : i < 120 ? 1n : i < 180 ? 2n : 0n);
    assert.deepEqual(
      Array.from(state.slice(1)),
      frames.slice(i * 8, i * 8 + 8),
    );
  }
  step(4n);
  assert.deepEqual(Array.from(state.slice(1)), [
    0n,
    64n,
    64n,
    12n,
    0n,
    3n,
    0n,
    1n,
  ]);
  step(9n);
  assert.equal(state[1], 0n);
  for (let i = 0; i < 45; i++) step();
  assert.equal(state[5], 1n);
  while (state[8] === 1n && state[1] < 500n) step(1n);
  assert.equal(state[8], 2n);
  const last = state.slice(1);
  step(2n);
  assert.deepEqual(state.slice(1), last);
  step(4n);
  for (let i = 0; i < 450; i++)
    step(state[3] > state[2] + 1n ? 2n : state[2] > state[3] + 1n ? 1n : 0n);
  assert(state[5] >= 10n);
  assert.equal(state[6], 3n);
}
