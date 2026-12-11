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
import { execFileSync } from "node:child_process";
const ledger = JSON.parse(
  execFileSync("python3", ["bench/archive.py"], { encoding: "utf8" }),
);
assert.equal(ledger.length, 119);
assert.equal(new Set(ledger.map((r) => r.tool)).size, 5);
assert.equal(ledger.filter((r) => r.better === "higher").length, 5);
assert.ok(ledger.every((r) => r.tab && r.context && r.peer));
import { graph } from "../site/charts.mjs";
assert.throws(
  () => graph("missing", [{ role: "blood", name: "bgrep", value: 1 }], "ms"),
  /Oil/,
);
assert.throws(
  () => laboratory({ dense: { tools: { bgrep: {} } } }, 0, false),
  /Oil/,
);
const initial = read("bench/results/initial-tools.json");
assert.equal(Object.keys(initial.results).length, 6);
assert.equal(tasks, 11);
assert.equal(
  laboratory(initial.results, 0, false).split('class="bar oil"').length - 1,
  6,
);
assert.ok(
  compiler(read("bench/results/initial-compiler.json")).includes("Fresh check"),
);
const previous = read("bench/results/previous-tools.json");
assert.deepEqual(Object.keys(previous.results), Object.keys(results));
for (const key of Object.keys(results)) {
  assert.equal(previous.results[key].sha256, results[key].sha256);
  assert.equal(previous.results[key].output_bytes, results[key].output_bytes);
}
assert.ok(
  compiler(read("bench/results/previous-compiler.json")).includes("One edit"),
);
const details = laboratory(results, 0, false, true);
assert.equal(details.split('<pre class="invocations"').length - 1, tasks);
assert.match(details, /\/lab\/ogrep -F -n &quot;fn &quot;/);
assert.ok(details.includes("\\t"));
const unsafeText = structuredClone(results.count);
unsafeText.tools.oil.command.push("<example>");
assert.ok(
  laboratory({ count: unsafeText }, 1, true, true).includes("&lt;example&gt;"),
);
const cli = read("bench/results/commands.json");
for (const metric of metrics.keys()) {
  const rows = laboratory(cli.results, metric, true, true)
    .split('<div class="line')
    .slice(1);
  assert.equal(rows.length, tasks);
  for (const row of rows) {
    for (const role of ["oil", "blood", "native"])
      assert.ok(row.includes('class="bar ' + role + '"'));
    assert.doesNotMatch(row, /NaN|undefined|Infinity/);
  }
}
const filtered = laboratory(cli.results, 0, false, false, "ojq");
assert.equal(filtered.split('class="bar oil"').length - 1, 2);
assert.match(filtered, /× Blood/);
assert.doesNotMatch(filtered, /ogrep/);
assert.match(laboratory(cli.results, 0, false, false, "ogrep"), /below Blood/);
