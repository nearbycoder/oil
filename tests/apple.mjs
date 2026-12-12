import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { applePlots } from "../scripts/apple.mjs";

const read = name => JSON.parse(readFileSync(new URL(
  "../bench/agent/apple-tools/" + name + ".json", import.meta.url,
)));
const first = read("first"), repeat = read("repeat");
const plots = applePlots(first, repeat);
const updated = read("updated"), updatedRepeat = read("updated-repeat");
const followup = applePlots(updated, updatedRepeat);
const number = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 5 }).format;

function checkPlot(plot, report, expectedLosses, expectedUncertain) {
  const rows = plot.split('<div class="line">').slice(1);
  assert.equal(rows.length, 17);
  assert.equal(rows.filter(row => row.includes('class="comparison ahead"')).length,
    17 - expectedLosses.length - expectedUncertain.length);
  const losses = [], uncertain = [];
  for (const [id, { oil, native }] of Object.entries(report.plan.cases)) {
    const { oil_ms, native_ms, paired_median_pct, status } = report.summary[id];
    const [row, extra] = rows.filter(line =>
      line.includes("<span>" + oil[0] + "</span>") &&
      line.includes("<span>" + number(oil_ms) + " ms</span>"));
    assert.ok(row && !extra, id);
    const bars = [...row.matchAll(/class="bar (\w+)"><span>(\w+)<\/span><div><i style="width:([.\d]+)%".*?<span>([.\d]+) ms<\/span>/g)];
    assert.equal(bars.length, 2);
    for (const [index, [role, tool, ms]] of [
      ["oil", oil[0], oil_ms], ["native", native[0].split("/").at(-1), native_ms],
    ].entries()) {
      const [, barRole, label, width, value] = bars[index];
      assert.deepEqual([barRole, label, value], [role, tool, number(ms)]);
      assert.equal(Number(width), 100 * ms / Math.max(oil_ms, native_ms));
    }
    const [, tone, note] = row.match(/class="comparison (\w+)">([^<]+)</);
    if (tone === "behind") losses.push(id);
    if (tone === "uncertain") uncertain.push(id);
    assert.equal(status, { ahead: "faster", behind: "slower", uncertain: "inconclusive" }[tone]);
    const signed = paired_median_pct.toFixed(2).replace("-", "−");
    const prefix = tone === "uncertain" ? "Inconclusive · " : "Oil time ";
    assert.equal(note, prefix + (paired_median_pct > 0 ? "+" : "") + signed + "%");
  }
  assert.deepEqual(losses.sort(), expectedLosses);
  assert.deepEqual(uncertain.sort(), expectedUncertain);
}

const originalLosses = ["accepted", "filter", "last_lines"];
checkPlot(plots.first, first, originalLosses, []);
checkPlot(plots.repeat, repeat, originalLosses, []);
checkPlot(followup.first, updated, [], ["last_lines"]);
checkPlot(followup.repeat, updatedRepeat, [], ["last_lines"]);
// The first updated run has a lower separate Oil median but positive paired change.
assert.ok(updated.summary.last_lines.oil_ms < updated.summary.last_lines.native_ms);
assert.match(followup.first, /Inconclusive · \+1\.11%/);
assert.match(followup.repeat, /Inconclusive · \+1\.67%/);

// A bound touching zero is inconclusive, even with 21 of 31 pairs on one side.
for (const delta of [-1, 0, 1]) {
  const changed = structuredClone(updatedRepeat);
  for (const [index, round] of changed.rounds.slice(changed.warmups).entries()) {
    const pair = round.find(([id]) => id === "last_lines");
    pair[2] = 1e6 + (index < 10 ? 0 : delta * 1e4);
    pair[3] = 1e6;
  }
  changed.summary.last_lines = {
    oil_ms: 1 + delta / 100, native_ms: 1, paired_median_pct: delta,
    interval_95_pct: [Math.min(0, delta), Math.max(0, delta)],
    wins: delta < 0 ? 21 : 0, ties: delta ? 10 : 31, losses: delta > 0 ? 21 : 0,
    status: "inconclusive",
  };
  checkPlot(applePlots(updated, changed).repeat, changed, [], ["last_lines"]);
  changed.summary.last_lines.status = delta > 0 ? "slower" : "faster";
  assert.throws(() => applePlots(updated, changed), assert.AssertionError);
}

// Reject swapped or duplicated runs, a changed platform, missing comparisons,
// malformed durations and captions that disagree with the raw pairs.
assert.throws(() => applePlots(repeat, first));
assert.throws(() => applePlots(first, first));
assert.throws(() => applePlots(updated, repeat));
assert.throws(() => applePlots(first, updatedRepeat));
for (const mutate of [
  run => run.host.machine = "x86_64",
  run => run.host.cpu = "Apple M1",
  run => run.warmups = 0,
  run => run.rounds.pop(),
  run => run.rounds[2].pop(),
  run => run.rounds[3][1] = run.rounds[3][0],
  run => run.rounds[4][0][2] = -1,
  run => run.rounds[5][0][3] = 0,
  run => run.plan.cases.accepted.native[0] = "/bin/jq",
  run => delete run.summary.last_lines,
  run => run.summary.accepted.status = "faster",
  run => run.summary.filter.paired_median_pct *= -1,
  run => run.summary.names.native_ms += 1,
  run => run.summary.sum.oil_ms += 1,
  run => run.summary.last_bytes.interval_95_pct.reverse(),
]) {
  const changed = structuredClone(repeat);
  mutate(changed);
  assert.throws(() => applePlots(first, changed), assert.AssertionError);
}
