import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { graph } from "../site/charts.mjs";

// Keep related command lines together in each run, independent of the
// execution order. Each label names the operation on this specific input.
const original = {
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
const withCounts = {
  line_count: ["wc", "Count lines"],
  byte_count: ["wc", "Count bytes"],
  ...original,
};

// Bind chart labels to the verified plans and system binaries. This also
// pins the permitted wc output hashes independently of the reported output.
const plans = new Map([
  ["44254eb72fd31660a268ecd9bcda5bb14e8158533b5a012cb75b88edea6b485e", original],
  ["87be2cb390c82642509eab2ceab5939e55e9013e018a8a9f796b9adbf4db6dcb", original],
  ["0080f5775bfc61ad0ef1614da2fe2c7afa317eb423992280bf7f2b18a0422cad", withCounts],
  ["4e6e4b32112888ec669f4fe3d6e3d736e137ab09aa607c1c1113d213ebad66b8", withCounts],
]);

function plot(report, seed, workloads) {
  const { host, plan, summary, rounds, warmups, runs } = report;
  assert.equal(report.schema, "oil.apple-tools.v1");
  assert.equal(report.seed, seed);
  assert.equal(report.clock, "perf_counter_ns");
  assert.deepEqual([host.machine, host.system, host.cpu, host.macos], ["arm64", "Darwin", "Apple M6", "27.3"]);
  assert.equal(plan.io, "regular files");
  assert.deepEqual(report.columns, ["case", "first", "oil_ns", "native_ns"]);
  assert.deepEqual([warmups, runs, rounds.length], [2, 31, 33]);
  const ids = Object.keys(workloads).sort();
  assert.deepEqual(Object.keys(plan.cases).sort(), ids);
  assert.deepEqual(Object.keys(summary).sort(), ids);
  if (workloads === withCounts) {
    assert.deepEqual(Object.keys(report.wc_stdout ?? {}).sort(), ["-c", "-l"]);
    for (const id of ["line_count", "byte_count"]) {
      const { native, wc_stdout } = plan.cases[id];
      const actual = report.wc_stdout[native[1]];
      assert.ok(wc_stdout.some(expected => isDeepStrictEqual(actual, expected)), id);
    }
  } else {
    assert.ok(!Object.hasOwn(report, "wc_stdout"));
  }
  const samples = Object.fromEntries(ids.map(id => [id, []]));
  for (const [index, round] of rounds.entries()) {
    assert.deepEqual(round.map(([id]) => id).sort(), ids);
    for (const pair of round) {
      assert.equal(pair.length, 4);
      const [id, first, oil, native] = pair;
      assert.ok(first === "oil" || first === "native");
      assert.ok([oil, native].every(n => Number.isSafeInteger(n) && n > 0));
      if (index >= warmups) samples[id].push([oil, native]);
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
    // The paired median can even have the opposite sign to the change
    // between medians. Only the paired interval determines the outcome.
    const changes = pairs.map(([a, b]) => 100 * (a - b) / b).sort(ascending);
    const low = changes[9], delta = changes[15], high = changes[21];
    const status = high < 0 ? "faster" : low > 0 ? "slower" : "inconclusive";
    assert.deepEqual(row, {
      oil_ms: median(0), native_ms: median(1),
      paired_median_pct: delta, interval_95_pct: [low, high], status,
      wins: changes.filter(n => n < 0).length,
      ties: changes.filter(n => n === 0).length,
      losses: changes.filter(n => n > 0).length,
    }, id);
    const tone = { faster: "ahead", slower: "behind", inconclusive: "uncertain" }[status];
    const prefix = status === "inconclusive" ? "Inconclusive · " : "Oil time ";
    const sign = delta < 0 ? "−" : delta > 0 ? "+" : "";
    const note = prefix + sign + Math.abs(delta).toFixed(2) + "%";
    return graph(title, [
      { role: "oil", name: oil[0], value: row.oil_ms },
      { role: "native", name: tool, value: row.native_ms },
    ], "ms", { peerNotes: [{ tone, note }] });
  }).join("");
}

export function applePlots(first, repeat) {
  assert.deepEqual(first.plan, repeat.plan);
  assert.deepEqual(first.peers, repeat.peers);
  const identity = createHash("sha256").update(JSON.stringify([first.plan, first.peers])).digest("hex");
  const workloads = plans.get(identity);
  assert.ok(workloads, "Unexpected Apple measurement plan or system binaries");
  return { first: plot(first, 44577, workloads), repeat: plot(repeat, 44578, workloads) };
}
