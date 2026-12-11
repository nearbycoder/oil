import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { metrics, laboratory } from "../site/charts.mjs";
const read = (name) => JSON.parse(readFileSync(name, "utf8"));
const { results, environment } = read("bench/results/linux-x86_64.json");
const tasks = Object.keys(results).length;
for (const m of metrics.keys()) {
  const html = laboratory(results, m, true);
  assert.doesNotMatch(html, /NaN|undefined|Infinity/);
  for (const key of ["oil", "blood", "native"])
    assert.equal(html.split('class="bar ' + key + '"').length - 1, tasks);
  assert.equal(
    html.split("<b style=").length - 1,
    m === 3 ? 0 : 3 * tasks * environment.runs,
  );
}
import { compiler } from "../site/charts.mjs";
const timings = compiler(read("bench/results/compiler.json"));
assert.equal(timings.split('class="line spread"').length - 1, 4);
assert.equal(timings.split("<b style=").length - 1, 104);
assert.doesNotMatch(timings, /undefined|NaN|Infinity/);
for (const [key, row] of Object.entries(results)) {
  const html = laboratory({ [key]: row }, 0, false);
  const blood = Object.keys(row.tools).find((tool) => tool.startsWith("b"));
  assert.ok(html.includes("<span>o" + blood.slice(1) + "</span>"));
  assert.doesNotMatch(html, /<span>[A-Z]/);
  const standalone = structuredClone(row);
  delete standalone.tools[blood];
  assert.doesNotMatch(
    laboratory({ [key]: standalone }, 0, false),
    /class="bar blood"/,
  );
}
