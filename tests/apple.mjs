import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { applePlots } from "../scripts/apple.mjs";

const read = name => JSON.parse(readFileSync(new URL(
  "../bench/agent/apple-tools/" + name + ".json", import.meta.url,
)));
const first = read("first"), repeat = read("repeat");
const plots = applePlots(first, repeat);
const number = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 5 }).format;

for (const [name, report] of Object.entries({ first, repeat })) {
  const rows = plots[name].split('<div class="line">').slice(1);
  assert.equal(rows.length, 17);
  assert.equal(rows.filter(row => row.includes('class="comparison ahead"')).length, 14);
  const losses = [];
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
    const loss = row.includes('class="comparison behind"');
    if (loss) losses.push(id);
    assert.equal(loss, status === "slower");
    assert.ok(row.includes("Oil time " + (loss ? "+" : "−") + Math.abs(paired_median_pct).toFixed(2) + "%"));
  }
  assert.deepEqual(losses.sort(), ["accepted", "filter", "last_lines"]);
}

// Reject swapped or duplicated runs, a changed platform, missing comparisons,
// malformed durations and captions that disagree with the raw pairs.
assert.throws(() => applePlots(repeat, first));
assert.throws(() => applePlots(first, first));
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
