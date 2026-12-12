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
const counts = read("counts"), countsRepeat = read("counts-repeat");
const initialCounts = applePlots(counts, countsRepeat);
const descriptors = read("descriptors"), descriptorsRepeat = read("descriptors-repeat");
const latest = applePlots(descriptors, descriptorsRepeat);
const number = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 5 }).format;

function checkPlot(plot, report, expectedLosses, expectedUncertain, tasks = 17) {
  const rows = plot.split('<div class="line">').slice(1);
  assert.equal(rows.length, tasks);
  assert.equal(rows.filter(row => row.includes('class="comparison ahead"')).length,
    tasks - expectedLosses.length - expectedUncertain.length);
  const losses = [], uncertain = [];
  for (const [id, { oil, native }] of Object.entries(report.plan.cases)) {
    const { oil_ms, native_ms, paired_median_pct, status } = report.summary[id];
    const [row, extra] = rows.filter(line =>
      line.includes("<span>" + oil[0] + "</span>") &&
      line.includes("<span>" + number(oil_ms) + " ms</span>"));
    assert.ok(row && !extra, id);
    if (id === "line_count") assert.match(row, /^<strong>Count lines</);
    if (id === "byte_count") assert.match(row, /^<strong>Count bytes</);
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
checkPlot(initialCounts.first, counts, ["byte_count"], ["last_lines"], 19);
checkPlot(initialCounts.repeat, countsRepeat, ["byte_count"], ["last_lines"], 19);
assert.match(initialCounts.first, /class="comparison behind">Oil time \+13\.20%/);
assert.match(initialCounts.repeat, /class="comparison behind">Oil time \+17\.61%/);
checkPlot(latest.first, descriptors, ["byte_count"], ["last_lines"], 19);
checkPlot(latest.repeat, descriptorsRepeat, ["byte_count"], ["last_lines"], 19);
// The first byte-count interval rounds to 0.00% at its lower bound.
// The unrounded value is positive, so this is still a win for macOS.
const lower = descriptors.summary.byte_count.interval_95_pct[0];
assert.ok(lower > 0 && lower < 0.005);
assert.match(latest.first, /class="comparison behind">Oil time \+5\.02%/);
assert.match(latest.repeat, /class="comparison behind">Oil time \+5\.46%/);
assert.deepEqual(descriptors.plan.cases, counts.plan.cases);
assert.deepEqual(descriptors.peers, counts.peers);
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
assert.throws(() => applePlots(counts, updatedRepeat));
assert.throws(() => applePlots(updated, countsRepeat));
assert.throws(() => applePlots(countsRepeat, counts));
assert.throws(() => applePlots(descriptorsRepeat, descriptors));
assert.throws(() => applePlots(descriptors, countsRepeat));
assert.throws(() => applePlots(counts, descriptorsRepeat));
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
  run => run.wc_stdout = counts.wc_stdout,
]) {
  const changed = structuredClone(repeat);
  mutate(changed);
  assert.throws(() => applePlots(first, changed), assert.AssertionError);
}

// Both runs must independently supply the observed raw wc output for each
// flag. The two flags have the same byte length but distinct SHA-256 values.
for (const mutate of [
  run => delete run.wc_stdout,
  run => delete run.wc_stdout["-c"],
  run => run.wc_stdout["-w"] = run.wc_stdout["-l"],
  run => run.wc_stdout["-c"] = run.wc_stdout["-l"],
  run => run.wc_stdout["-l"].bytes--,
  run => run.wc_stdout["-l"].sha256 = "0".repeat(64),
  run => run.clock = "time_ns",
  run => run.rounds[0].pop(),
  run => run.rounds[1][0][2] = 0,
  run => run.rounds[2][0][1] = "system",
  run => run.rounds[3][0].push(0),
  run => run.summary.byte_count.status = "faster",
  run => run.summary.byte_count.losses--,
  run => run.summary.line_count.wins--,
  run => run.summary.last_lines.ties++,
]) {
  const [a, b] = structuredClone([counts, countsRepeat]);
  mutate(a);
  mutate(b);
  assert.throws(() => applePlots(a, countsRepeat), assert.AssertionError);
  assert.throws(() => applePlots(counts, b), assert.AssertionError);
}

// Matching each other is insufficient if both plans depart from the verified
// fixture, command, expected output or executable.
for (const mutate of [
  run => run.plan.cases.byte_count.oil[1] = run.plan.cases.byte_count.native[1] = "-l",
  run => run.plan.cases.line_count.stdin = "data/csv",
  run => run.plan.cases.byte_count.wc_stdout.push(run.wc_stdout["-c"] = run.wc_stdout["-l"]),
  run => run.plan.cases.line_count.stdout.bytes++,
  run => run.plan.tools.owc.image.bytes++,
  run => delete run.peers["/usr/bin/wc"],
]) {
  const [a, b] = structuredClone([counts, countsRepeat]);
  mutate(a);
  mutate(b);
  assert.throws(() => applePlots(a, b), assert.AssertionError);
}
