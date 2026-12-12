import assert from "node:assert/strict";
import { graph } from "../site/charts.mjs";

// Keep related command lines together in both runs, independent of the
// execution order. Each label names the operation on this specific input.
const workloads = {
  first_lines: ["head", "First 10,000 lines"],
  first_bytes: ["head", "First 1 MiB"],
  last_lines: ["tail", "Last 1,000 lines"],
  last_bytes: ["tail", "Last 64 KiB"],
  cut_field: ["cut", "Second CSV field"],
  cut_bytes: ["cut", "Bytes 1–8 per line"],
  duplicates: ["uniq", "Repeated lines"],
  singletons: ["uniq", "Singleton lines"],
  paste_pairs: ["paste", "Pair adjacent lines"],
  paste_serial: ["paste", "Join with commas"],
  upper: ["tr", "Uppercase ASCII"],
  delete_digits: ["tr", "Delete digits"],
  sum: ["awk", "Sum CSV column 3"],
  filter: ["awk", "Filter and reorder CSV"],
  paths: ["jq", "JSON paths"],
  names: ["jq", "Decode JSON names"],
  accepted: ["jq", "Filter JSON events"],
};

function plot(report, seed) {
  const { host, plan, summary, rounds, warmups, runs } = report;
  assert.equal(report.schema, "oil.apple-tools.v1");
  assert.equal(report.seed, seed);
  assert.deepEqual([host.machine, host.system, host.cpu, host.macos], ["arm64", "Darwin", "Apple M6", "27.3"]);
  assert.equal(plan.io, "regular files");
  assert.deepEqual(report.columns, ["case", "first", "oil_ns", "native_ns"]);
  assert.deepEqual([warmups, runs, rounds.length], [2, 31, 33]);
  const ids = Object.keys(workloads).sort();
  assert.deepEqual(Object.keys(plan.cases).sort(), ids);
  assert.deepEqual(Object.keys(summary).sort(), ids);
  const samples = Object.fromEntries(ids.map(id => [id, []]));
  for (const round of rounds.slice(warmups)) {
    assert.deepEqual(round.map(([id]) => id).sort(), ids);
    for (const [id, , oil, native] of round) {
      assert.ok([oil, native].every(n => Number.isSafeInteger(n) && n > 0));
      samples[id].push([oil, native]);
    }
  }

  const ascending = (a, b) => a - b;
  return Object.entries(workloads).map(([id, [tool, title]]) => {
    const { oil, native } = plan.cases[id];
    assert.equal(native[0], "/usr/bin/" + tool);
    assert.deepEqual(oil, ["o" + tool, ...native.slice(1)]);
    const row = summary[id];
    const pairs = samples[id];
    const median = i => pairs.map(pair => pair[i]).sort(ascending)[15] / 1e6;
    assert.equal(row.oil_ms, median(0), id);
    assert.equal(row.native_ms, median(1), id);
    // The median paired percentage differs from the percentage between medians.
    const changes = pairs.map(([a, b]) => 100 * (a - b) / b).sort(ascending);
    assert.equal(row.paired_median_pct, changes[15], id);
    assert.deepEqual(row.interval_95_pct, [changes[9], changes[21]], id);
    const slower = row.oil_ms > row.native_ms;
    assert.ok(slower ? changes[9] > 0 : changes[21] < 0, id);
    assert.equal(row.status, slower ? "slower" : "faster", id);
    const tone = slower ? "behind" : "ahead";
    const note = "Oil time " + (slower ? "+" : "−") + Math.abs(changes[15]).toFixed(2) + "%";
    return graph(title, [
      { role: "oil", name: oil[0], value: row.oil_ms },
      { role: "native", name: tool, value: row.native_ms },
    ], "ms", { peerNotes: [{ tone, note }] });
  }).join("");
}

export function applePlots(first, repeat) {
  assert.deepEqual(first.plan, repeat.plan);
  assert.deepEqual(first.peers, repeat.peers);
  return { first: plot(first, 44577), repeat: plot(repeat, 44578) };
}
