import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { arrayPlots, pairedRead } from "../scripts/array-reads.mjs";

const read = name => readFileSync(new URL("../bench/agent/array-reads-next/" + name, import.meta.url), "utf8");
const reports = ["raw.json", "repeat.json"].map(file => JSON.parse(read(file)));
const html = arrayPlots(...reports);
assert.equal(html.match(/class="read-track"/g).length, 12);
assert.ok(html.includes("Previous +2.84%"));
assert.ok(html.includes("Direct −3.45%"));

// Check every plotted median and both interval endpoints against the
// independently generated Python report, including the reversed orders.
const tables = read("results.md").split(/^## \d+ pairs per job/gm).slice(1);
assert.equal(tables.length, 2);
for (const [i, table] of tables.entries()) {
  const rows = table.split("\n").filter(line => /^\| .L[PN]\/run\//.test(line));
  assert.equal(rows.length, 12);
  for (const line of rows) {
    const [, key, , , estimate] = line.split("|");
    const { median, low, high } = pairedRead(reports[i], key.trim().slice(1, -1));
    const expected = estimate.match(/[+-]\d+\.\d+/g).map(Number);
    assert.deepEqual([median, low, high].map(x => Number(x.toFixed(2))), expected);
    const legend = key.includes("LP/") ? "Previous" : "Direct";
    const [m, lo, hi] = estimate.match(/[+-]\d+\.\d+/g).map(x => x.replace("-", "−") + "%");
    assert.ok(html.includes(legend + " " + m + ", 95% interval " + lo + " to " + hi));
  }
}

const [first, repeat] = reports;
assert.throws(() => arrayPlots(repeat, first));
for (const change of [
  r => r.rounds.pop(),
  r => r.rounds[3].push(r.rounds[3].find(row => row[0] === "LN/run/fares/miss")),
  r => { r.rounds[3].find(row => row[0] === "LP/run/shifts/mostly")[1] = "NN"; },
  r => { r.rounds[3].find(row => row[0] === "LN/run/shifts/mixed")[2] = 0; },
]) {
  const invalid = structuredClone(first);
  change(invalid);
  assert.throws(() => arrayPlots(invalid, repeat));
}
