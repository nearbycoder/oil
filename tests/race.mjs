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

import { readFileSync } from "node:fs";
import { raceHTML } from "../site/race.mjs";
import { startRace } from "../site/replay.mjs";
const dataset = (name) =>
  JSON.parse(
    readFileSync(
      new URL("../bench/levenshtein/" + name + ".json", import.meta.url),
    ),
  );
const legacy = dataset("results"),
  modern = dataset("modern");
const markup = raceHTML(legacy, modern);
assert.throws(() => raceHTML(modern, legacy));
const boards = markup
  .split("<figure ")
  .slice(1)
  .map((section) => section.split("</figure>")[0]);
assert.equal(boards.length, 3);
for (const [i, study] of [legacy, modern].entries()) {
  const lanes = [
    ...boards[i + 1].matchAll(
      /class="racer[^"]*" data-origin="measured" data-ms="([^"]+)"/g,
    ),
  ];
  assert.equal(lanes.length, study.results.length);
  assert.deepEqual(
    lanes.map((x) => Number(x[1])),
    field(study).map((r) => r.median_ms),
  );
  assert.equal(boards[i + 1].match(/is-oil/g).length, 1);
  assert.ok(!boards[i + 1].includes("blood"));
}
assert.equal(boards[0].match(/data-origin="reported"/g).length, 15);
assert.equal(boards[0].match(/data-origin="measured"/g).length, 1);
assert.match(boards[0], /is-oil/);
assert.ok(boards[0].includes("304.9 ms"));
assert.ok(
  boards[0].includes(
    duration(legacy.results.find((r) => r.id === "oil").median_ms),
  ),
);
assert.match(boards[0], /data-course="reference"\s*>/);
assert.match(markup, /data-race="reference" aria-pressed="true"/);
assert.match(markup, /same-machine comparison/);

// Run the actual replay controller on a manual frame clock, including visibility
// and a live OS motion preference change, without a browser dependency.
function track(reduce = false) {
  const widget = () => ({
    style: {
      setProperty(k, v) {
        this[k] = v;
      },
    },
    setAttribute(k, v) {
      this[k] = v;
    },
    addEventListener(k, fn) {
      this[k] = fn;
    },
  });
  const controls = Object.fromEntries(
    [".race-toggle", ".race-again", ".race-first", "input", ".race-timer"].map(
      (k) => [k, widget()],
    ),
  );
  const marks = [widget(), widget()];
  const racers = marks.map((mark, i) => ({
    dataset: { ms: [10, 40][i] },
    querySelector: () => mark,
  }));
  const doc = widget(),
    motion = { ...widget(), matches: reduce };
  let see,
    callback = null;
  startRace(
    {
      ownerDocument: doc,
      classList: { toggle() {} },
      querySelector: (k) => controls[k],
      querySelectorAll: (k) =>
        k === ".racer" ? racers : Object.values(controls),
    },
    {
      matchMedia: () => motion,
      IntersectionObserver: class {
        constructor(enter) {
          see = (show) => enter([{ isIntersecting: show }]);
        }
        observe() {}
      },
      requestAnimationFrame(fn) {
        assert.equal(callback, null);
        callback = fn;
        return 1;
      },
      cancelAnimationFrame() {
        callback = null;
      },
    },
  );
  return {
    doc,
    controls,
    marks,
    motion,
    see,
    scheduled: () => !!callback,
    frame(t) {
      let f = callback;
      callback = null;
      f(t);
    },
  };
}
const t = track();
assert.ok(!t.scheduled());
t.see(true);
t.frame(0);
t.frame(1800);
assert.deepEqual(
  t.marks.map((m) => m.style["--done"]),
  [0.5, 0.125],
);
t.see(false);
assert.ok(!t.scheduled());
t.see(true);
t.frame(30000);
t.frame(31800);
assert.ok(t.scheduled());
assert.deepEqual(
  t.marks.map((m) => m.style["--done"]),
  [1, 0.25],
);
t.frame(37200);
assert.equal(t.controls[".race-toggle"]["aria-label"], "Pause race");
assert.deepEqual(
  t.marks.map((m) => m.style["--done"]),
  [1, 1],
);
t.frame(38000);
assert.equal(t.controls.input.value, 1000);
t.frame(38101);
assert.equal(t.controls.input.value, 0);
t.frame(39901);
assert.equal(t.controls.input.value, 200);
t.frame(47101);
t.frame(48101);
assert.equal(t.controls.input.value, 0);
assert.ok(t.scheduled());
t.controls[".race-again"].click();
t.frame(40000);
t.frame(41000);
t.controls[".race-toggle"].click();
assert.ok(!t.scheduled());
t.controls.input.value = 100;
t.controls.input.input();
assert.equal(t.marks[0].style["--done"], 0.25);
t.controls[".race-first"].click();
assert.equal(t.marks[1].style["--done"], 0.25);
t.controls[".race-toggle"].click();
t.doc.hidden = true;
t.doc.visibilitychange();
assert.ok(!t.scheduled());
t.doc.hidden = false;
t.doc.visibilitychange();
assert.ok(t.scheduled());
t.motion.matches = true;
t.motion.change();
assert.ok(!t.scheduled());
const quiet = track(true);
quiet.see(true);
assert.ok(!quiet.scheduled());
quiet.controls[".race-again"].click();
assert.ok(quiet.scheduled());

quiet.frame(0);
quiet.frame(9000);
assert.equal(quiet.controls.input.value, 1000);
assert.ok(!quiet.scheduled());
