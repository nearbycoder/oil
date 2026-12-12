import assert from "node:assert/strict";
import {
  elapsed,
  progress,
  field,
  firstFinish,
  reference,
  duration,
} from "../site/race.mjs";
const baseline = {
  schema: "oil.levenshtein.v1",
  suite: "legacy",
  environment: { runs: 3, timing: "process" },
  workload: { words: 88, pairs: 7656, checksum: 7 },
  results: ["oil", "zig", "rust"].map((id, i) => ({
    id,
    median_ms: 3 - i,
    checksum: 7,
    samples_ms: [4 - i, 2.2 - i, 3 - i],
  })),
};
assert.deepEqual(
  field(baseline).map((r) => r.id),
  ["rust", "zig", "oil"],
);
assert.equal(baseline.results[0].id, "oil");
for (const mutate of [
  (s) => s.results.shift(),
  (s) => (s.results[1].id = "oil"),
  (s) => s.results.push(reference[0]),
  (s) => s.results[0].samples_ms.pop(),
  (s) => (s.results[1].samples_ms[2] = 0),
  (s) => (s.results[1].median_ms = 1),
  (s) => (s.results[0].checksum = 554324),
  (s) => (s.workload.pairs = 2556),
  (s) => (s.environment.timing = "kernel"),
  (s) => (s.suite = "modern"),
]) {
  const s = structuredClone(baseline);
  mutate(s);
  assert.throws(() => field(s));
}
assert.equal(reference.length, 15);
assert.deepEqual(
  reference.map((r) => r.median_ms),
  [
    304.9, 379.5, 391.5, 399.3, 485.3, 494.7, 783.7, 821.7, 873.1, 1070, 1070,
    4980, 12390, 24500, 35900,
  ],
);
for (const [first, last] of [
  [304.9, 35900],
  [41, 52],
  [7, 7],
  [0.05, 76800],
]) {
  assert.equal(elapsed(0, first, last), 0);
  assert.equal(elapsed(firstFinish, first, last), first);
  assert.equal(elapsed(1, first, last), last);
  let prev = 0;
  for (let i = 0; i <= 1000; i++) {
    const t = elapsed(i / 1000, first, last);
    assert.ok(t >= prev && t <= last);
    assert.ok(progress(t, first) >= progress(t, last));
    prev = t;
  }
}
assert.equal(progress(2, 4), 0.5);
assert.equal(progress(7, 4), 1);
assert.equal(duration(310.11), "310.11 ms");
assert.equal(duration(35900), "35.90 s");
