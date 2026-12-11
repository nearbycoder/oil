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
