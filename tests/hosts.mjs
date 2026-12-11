import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { handler, loadOil, step } from "../examples/host.mjs";

const game = await loadOil(await readFile(process.argv[2]));
const policy = await loadOil(await readFile(process.argv[3]));

let position = 100;
for (let frame = 0; frame < 60; frame++) position = step(game, position, 17);
assert.equal(position, 96);
assert.throws(() => step(game, -1, 23), RangeError);
const state = { active: 1, limit: 2, bytes: 512, requests: 4 };
const handle = handler(policy, () => state);
const request = new Request("https://oil.example/load");
assert.deepEqual(await handle(request).json(), { averageBytes: "128" });
state.requests = 0;
assert.deepEqual(await handle(request).json(), { averageBytes: "0" });
state.requests = 1;
state.bytes = (1n << 64n) - 1n;
assert.deepEqual(await handle(request).json(), { averageBytes: String(state.bytes) });
state.active = 2;
assert.equal(handle(request).status, 503);
assert.equal(handle(new Request("https://oil.example/")).status, 404);
