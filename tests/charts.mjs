import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { metrics, laboratory, chartControls, pipeRounds } from "../site/charts.mjs";
import { measurement } from "../site/view.mjs";
for (const [suite, expected] of [
  ["freestanding", /self-hosted compiler/],
  ["streams", /through a pipe/],
  ["commands", /libjq/],
  [undefined, /yyjson/],
]) {
  const caption = measurement({ suite, runs: 31 }, true);
  assert.match(caption, expected);
  assert.match(caption, /31 runs.*Dots/);
  if (suite === "freestanding" || suite === "streams")
    assert.doesNotMatch(caption, /libjq|yyjson/);
}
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
import { compatibility, highlights, compiler, selfhost, compilerScaling, integratedBuilds, applicationBuilds } from "../site/charts.mjs";
const builds = read("bench/results/selfhost.json");
const bars = selfhost(builds);
assert.equal(bars.split('class="bar oil"').length - 1, 4);
assert.equal(bars.split('class="bar earlier"').length - 1, 4);
assert.doesNotMatch(bars, /NaN|undefined|Infinity/);
for (const row of builds.results) {
  assert.ok(bars.includes(row.speedup.toFixed(2) + "× build speed"));
  for (const side of [row.before, row.after]) {
    assert.equal(side.samples_ms.length, builds.environment.runs);
    assert.equal([...side.samples_ms].sort((a, b) => a - b)[15], side.median_ms);
  }
}
assert.throws(() => selfhost({ results: [{ ...builds.results[0], after: { median_ms: 0 } }] }));
const scaling = read("bench/language/results.json");
for (const file of ["results", "busy"]) {
  const applications = read("bench/compile-apps/" + file + ".json");
  const plot = applicationBuilds(applications, scaling);
  for (const role of ["oil", "earlier"])
    assert.equal(plot.split('class="bar ' + role + '"').length - 1, 6);
  assert.match(plot, /Crude gallery · ARM64/);
  assert.match(plot, /ojq · x64/);
  assert.doesNotMatch(plot, /NaN|undefined|Infinity/);
  const corrupt = structuredClone(applications);
  corrupt.results["gallery/linux-x64"].median_ms.after++;
  assert.throws(() => applicationBuilds(corrupt, scaling), /Inconsistent compiler samples/);
  delete corrupt.results["gallery/linux-x64"];
  assert.throws(() => applicationBuilds(corrupt, scaling), /Incomplete application/);
  applications.compilers.after.sha256 = "different";
  assert.throws(() => applicationBuilds(applications, scaling), /same compiler/);
}
const jobs = compilerScaling(scaling);
for (const role of ["oil", "earlier"])
  assert.equal(jobs.split('class="bar ' + role + '"').length - 1, 8);
assert.doesNotMatch(jobs, /NaN|undefined|Infinity/);
assert.match(jobs, /8,193 functions · x64/);
assert.match(jobs, /33 files · ARM64/);
assert.throws(() => compilerScaling({ ...scaling, results: scaling.results.slice(1) }));
const duplicated = [...scaling.results];
duplicated[0] = duplicated[1];
assert.throws(() => compilerScaling({ ...scaling, results: duplicated }));
const altered = structuredClone(scaling);
altered.results[0].before.median_ms++;
assert.throws(() => compilerScaling(altered));
const ordered = read("bench/language/order.json");
const callers = read("bench/language/callers.json");
assert.equal(compilerScaling(callers).split('class="bar oil"').length - 1, 8);
assert.deepEqual(callers.compilers, scaling.compilers);
assert.deepEqual(ordered.compilers.after, scaling.compilers.after);
for (const [i, row] of ordered.results.entries()) {
  const direct = scaling.results[i], reverse = callers.results[i];
  for (const key of ["id", "target", "stdout"]) {
    assert.equal(row[key], direct[key]);
    assert.equal(row[key], reverse[key]);
  }
  assert.equal(row.input_sha256, direct.input_sha256);
  assert.equal(row.forward_input_sha256, reverse.input_sha256);
  assert.equal(row.before.output_sha256, direct.after.output_sha256);
  assert.equal(row.after.output_sha256, reverse.after.output_sha256);
}
const orderPlot = compilerScaling(ordered, true);
assert.equal(orderPlot.split("<span>caller</span>").length - 1, 8);
assert.equal(orderPlot.split("<span>callee</span>").length - 1, 8);
for (const row of ordered.results) {
  const delta = ((row.after.median_ms / row.before.median_ms - 1) * 100).toFixed(1);
  assert.ok(orderPlot.includes(delta + "% build time"));
}
assert.throws(() => compilerScaling(ordered));
assert.throws(() => compilerScaling(scaling, true));
const integrated = read("bench/order-followup/integrated.json");
const latest = integratedBuilds(integrated, ordered);
for (const [plot, suffix] of [[latest.callees, ""], [latest.callers, "-forward"]]) {
  const rows = plot.split('<div class="line">').slice(1);
  assert.equal(rows.length, 8);
  assert.doesNotMatch(plot, /NaN|undefined|Infinity|× build speed/);
  assert.match(plot, /8,193 functions · x64/);
  assert.match(plot, /33 files · ARM64/);
  for (const [i, { id, target }] of ordered.results.entries()) {
    const { before, after } = integrated.results[id + suffix + "/" + target];
    const delta = 100 * (after.median_ms - before.median_ms) / before.median_ms;
    assert.ok(rows[i].includes(delta.toFixed(2) + "% build time"));
    assert.match(rows[i], /class="bar oil"><span>after<\/span>/);
    assert.match(rows[i], /class="bar earlier"><span>before<\/span>/);
  }
}
const job = "fanout-forward/linux-arm64";
const slower = structuredClone(integrated);
slower.results[job].after.samples_ns.fill(10_000_000);
slower.results[job].after.median_ms = 10;
slower.results[job].before.samples_ns.fill(8_000_000);
slower.results[job].before.median_ms = 8;
assert.match(integratedBuilds(slower, ordered).callers, /\+25\.00% build time/);
for (const change of [
  (s) => s.runs--,
  (s) => s.sha256.after = s.sha256.before,
  (s) => delete s.results[job],
  (s) => s.results[job] = s.results["fanout/linux-arm64"],
  (s) => s.results[job].output_sha256 = "different",
  (s) => s.results[job].after.samples_ns.pop(),
  (s) => s.results[job].before.median_ms++,
]) {
  const invalid = structuredClone(integrated);
  change(invalid);
  assert.throws(() => integratedBuilds(invalid, ordered), /integrated|compiler samples/);
}
const parserStudy = read("bench/agent/compiler.json");
const apps = read("bench/agent/applications.json");
const parserPlots = integratedBuilds(parserStudy, ordered, apps);
for (const plot of [parserPlots.callees, parserPlots.callers]) {
  assert.equal(plot.split('class="bar oil"').length - 1, 8);
  assert.equal(plot.split('class="bar earlier"').length - 1, 8);
  assert.doesNotMatch(plot, /NaN|undefined|Infinity/);
}
const appPlot = applicationBuilds(apps, {compilers: {
  before: {sha256: parserStudy.sha256.before}, after: {sha256: parserStudy.sha256.after},
}});
assert.equal(appPlot.split('class="bar oil"').length - 1, 6);
assert.match(appPlot, /Crude gallery · ARM64/);
assert.throws(() => integratedBuilds(parserStudy, ordered), /integrated/);
for (const change of [
  (s) => s.compilers.before.sha256 = s.compilers.after.sha256,
  (s) => s.compilers.after.sha256 = s.compilers.before.sha256,
  (s) => s.results["oil/linux-x64"].output_sha256 = "wrong",
]) {
  const badApps = structuredClone(apps);
  change(badApps);
  assert.throws(() => integratedBuilds(parserStudy, ordered, badApps), /integrated/);
}
import { commandBuilds, checkSessions, compilerCosts, readerCosts, bodyReuse } from "../site/charts.mjs";
const updates = read("bench/updates/compiler.json");
const projects = read("bench/updates/applications.json");
const commands = read("bench/updates/commands.json");
const latestPlots = integratedBuilds(updates, ordered, projects);
for (const plot of Object.values(latestPlots))
  assert.equal(plot.split('class="bar oil"').length - 1, 8);
const { peers, changes } = commandBuilds(commands, projects);
for (const name of ["ofd", "ogrep", "oawk", "ojq", "odu"]) {
  assert.ok(peers.includes("<span>" + name + "</span>"));
  assert.ok(changes.includes("<span>" + name + "</span>"));
}
assert.equal(peers.split('class="bar native"').length - 1, 5);
assert.equal(peers.split('class="bar blood"').length - 1, 2);
assert.match(peers, /above Blood/);
assert.equal(changes.split('class="bar earlier"').length - 1, 5);
for (const mutate of [
  s => s.results.odu.tools.after.samples_ns.pop(),
  s => s.results.ojq.tools.jq.median_ms++,
  s => s.results.ofd.tools.after.version = "unrelated",
  s => delete s.results.oawk.tools.bawk,
  s => s.revisions.before = "wrong",
]) {
  const damaged = structuredClone(commands);
  mutate(damaged);
  assert.throws(() => commandBuilds(damaged, projects));
}
const followup = read("bench/updates/command-followup.json");
const second = commandBuilds(followup, projects, commands);
const sessions = read("bench/agent/changes/linux-x64.json");
const stages = checkSessions(sessions, followup);
function comparisonRows(markup, count) {
  const rows = markup.split('<div class="line">').slice(1);
  assert.equal(rows.length, count);
  for (const row of rows) {
    assert.equal(row.split('class="bar oil"').length - 1, 1);
    assert.doesNotMatch(row, /<span>[A-Z]|undefined|NaN|Infinity/);
  }
  return rows;
}
for (const markup of [second.changes, second.peers]) {
  const rows = comparisonRows(markup, 5);
  for (const [i, name] of Object.keys(followup.results).entries()) {
    assert.ok(rows[i].includes('<div class="bar oil"><span>' + name + '</span>'));
    assert.equal(followup.results[name].tools.before.executable_sha256,
      commands.results[name].tools.after.executable_sha256);
  }
}
assert.equal(second.peers.split('class="bar blood"').length - 1, 2);
assert.equal(second.peers.split('class="bar native"').length - 1, 5);
assert.match(second.peers, /Exclude .*?Oil · gap uncertain/);
assert.equal(second.changes.split('class="comparison uncertain"').length - 1, 4);
assert.match(second.changes, /\+14\.0% · uncertain/);
assert.match(second.changes, /-16\.1% wall time/);
for (const mutate of [
  s => s.revisions.before = commands.revisions.before,
  s => s.compilers.before.compiler_sha256 = commands.compilers.before.compiler_sha256,
  s => s.results.odu.tools.before.executable_sha256 = s.results.odu.tools.after.executable_sha256,
  s => s.results.odu.tools.bdu.executable_bytes++,
  s => s.results.ofd.tools.fd.command.push("--other"),
  s => s.results.ogrep.tools.after.command[1] = "-Eauto",
  s => s.inputs.events.sha256 = s.inputs.source.sha256,
  s => s.results.ojq.output_sha256 = s.results.odu.output_sha256,
  s => s.results.ojq.input = "table",
  s => s.order[0].reverse(),
  s => s.results.odu.paired_after_minus_before.wins++,
  s => s.results.odu.paired_after_minus_before.interval_95_ms[1] = 1,
  s => s.results.ogrep.tools.after.warmups_ns.pop(),
  s => s.results.oawk.tools.before.samples_ns[5] = -1,
]) {
  const damaged = structuredClone(followup);
  mutate(damaged);
  assert.throws(() => commandBuilds(damaged, projects, commands));
}
assert.deepEqual(Object.keys(stages), ["total", "cold", "warm", "invalid", "recovery"]);
const microseconds = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 5 });
for (const [stage, html] of Object.entries(stages)) {
  const rows = comparisonRows(html, 3);
  for (const [i, result] of Object.values(sessions.results).entries()) {
    const times = (stage === "total" ? result.four_responses : result.phases[stage]).median_ms;
    assert.match(rows[i], /class="bar oil"><span>ocheck<\/span>/);
    assert.match(rows[i], /class="bar earlier"><span>oil<\/span>/);
    for (const value of Object.values(times))
      assert.ok(rows[i].includes(microseconds.format(1000 * value) + " µs"));
  }
}
assert.match(stages.cold, /Small program<small class="comparison behind">\+6\.7% wall time/);
assert.match(stages.cold, /Packet decoder<small class="comparison uncertain">\+0\.7% · uncertain/);
assert.match(stages.total, /-39\.0% wall time/);
assert.match(stages.total, /-26\.2% wall time/);
// Both warmup observations must be validated but excluded from all medians.
const warmups = structuredClone(sessions);
warmups.results.smoke.phases.cold.ocheck_ns.splice(0, 2, 1, 1);
assert.deepEqual(checkSessions(warmups, followup), stages);
for (const mutate of [
  s => s.revision = followup.revisions.after,
  s => s.ocheck_sha256 = s.bootstrap_sha256["seeds/oil-linux-x64"],
  s => s.bootstrap_sha256["seeds/oil-linux-x64"] = commands.compilers.after.compiler_sha256,
  s => s.order[1][0] = s.order[1][1],
  s => s.environment.runs--,
  s => delete s.results.opaste,
  s => s.results.smoke.phases.cold.source_sha256 = s.bootstrap_sha256["oil.oil"],
  s => s.results.smoke.phases.warm.source_sha256 = s.bootstrap_sha256["oil.oil"],
  s => s.results.packet.phases.recovery.response.reused++,
  s => s.results.packet.phases.invalid.response.ok = true,
  s => s.results.packet.phases.invalid.response.diagnostics[0].message = "other",
  s => s.results.packet.phases.cold.oneshot_ns[0] = 0,
  s => s.results.packet.phases.warm.ocheck_ns.pop(),
  s => s.results.opaste.phases.invalid.median_ms.ocheck++,
  s => s.results.smoke.four_responses.median_ms.ocheck++,
  s => s.results.smoke.four_responses.ocheck_minus_oneshot.losses++,
  s => s.results.smoke.phases.cold.ocheck_minus_oneshot.interval_95_ms[0] *= -1,
]) {
  const damaged = structuredClone(sessions);
  mutate(damaged);
  assert.throws(() => checkSessions(damaged, followup));
}
const cost = read("bench/agent/compiler-cost/raw.json");
const batch = read("bench/agent/compiler-cost/batch.json");
const plots = compilerCosts(cost, batch, sessions, updates);
const workloads = {
  tools: ["oil", "ogrep", "ofd", "odu", "ojq", "oawk", "ofmt", "oindex"],
  generated: ["many_functions", "many_functions-forward", "fanout", "fanout-forward",
    "deep_chain", "deep_chain-forward", "repeated_files", "repeated_files-forward", "records"],
};
const probes = ["oil", "ojq", "many_functions", "fanout", "records"];
const seen = [];
for (const [panel, html] of Object.entries(plots)) {
  const [axis, cpu] = panel.split("-");
  const names = cpu ? workloads[axis] : probes;
  const report = ["plain", "mapped"].includes(panel) ? batch : cost;
  const rows = comparisonRows(html, names.length);
  for (const [i, name] of names.entries()) {
    const key = cpu ? "total/" + name + "/linux-" + cpu : panel + "/" + name;
    seen.push(key);
    const { before, after } = report.results[key];
    const [title, newer, older] = rows[i].split('<div class="bar ');
    assert.ok(newer.startsWith('oil"><span>' + (panel === "map" ? "oil --map" : "oil") + "</span>"));
    assert.ok(older.startsWith('earlier"><span>' + (panel === "map" ? "oil" : "prior") + "</span>"));
    const ascending = (a, b) => a - b;
    for (const [bar, side] of [[newer, after], [older, before]]) {
      const median = [...side.samples_ns].sort(ascending)[30];
      assert.ok(bar.includes(microseconds.format(median / 1e6) + " ms"), key);
    }
    const deltas = after.samples_ns.map((n, i) => 100 * (n / before.samples_ns[i] - 1)).sort(ascending);
    const tone = deltas[22] > 0 ? "behind" : deltas[38] < 0 ? "ahead" : "uncertain";
    assert.ok(title.includes('class="comparison ' + tone + '"'), key);
    assert.ok(title.includes(deltas[30].toFixed(2) + "%"), key);
    assert.equal(title.includes(" · flagged"), Boolean(cpu) && deltas[22] > 5, key);
    assert.equal(title.includes(" · uncertain"), tone === "uncertain", key);
  }
}
assert.deepEqual(seen.sort(), [...Object.keys(cost.results), ...Object.keys(batch.results)].sort());
assert.equal(Object.values(plots).join("").split(" · flagged").length - 1, 9);
// The x64 fanout interval starts at 4.99973% even though it rounds to 5.00%.
assert.match(plots["generated-x64"], /\+5\.51%<\/small>/);
assert.match(plots.a2fec08, /\+16\.96%/);
assert.match(plots.map, /\+385\.50%/);
assert.match(plots.mapped, /-46\.59%/);
assert.match(plots.plain, /-0\.23% · uncertain/);
for (const mutate of [
  s => s.failures.push("wrong output"),
  s => s.runs--,
  s => s.pair_order_first_side[1][0] = s.pair_order_first_side[1][1],
  s => s.compilers[sessions.revision].sha256 = s.compilers[s.source_revision].sha256,
  s => s.inputs.fanout.files.push("extra.oil"),
  s => s.outputs["deep_chain/linux-arm64"].sha256 = s.outputs["deep_chain/linux-x64"].sha256,
  s => delete s.results["total/ofmt/linux-x64"],
  s => s.results["map/ojq"].before.warmups_ns.pop(),
  s => s.results["bd2505a/records"].after.samples_ns[0] = -1,
  (_, b) => b.environment.filesystem = "btrfs",
  (_, b) => b.pair_order_first_side.pop(),
  (_, b) => b.source_revision = sessions.revision,
  (_, b) => b.compilers.after.revision = b.compilers.before.revision,
  (_, b) => b.inputs.oil.sha256 = b.inputs.ojq.sha256,
  (_, b) => b.outputs.fanout.bytes++,
  (_, b) => b.maps.ojq.points++,
  (_, b) => b.writes["plain/oil"].before.syscw++,
  (_, b) => b.writes["mapped/many_functions"].after.wchar--,
  (_, b) => b.results["plain/oil"].before.samples_ns.pop(),
  (_, b) => b.results["mapped/ojq"].after.samples_ns[0] = 0,
]) {
  const damaged = structuredClone(cost), repeat = structuredClone(batch);
  mutate(damaged, repeat);
  assert.throws(() => compilerCosts(damaged, repeat, sessions, updates));
}
const readerStudy = read("bench/agent/const-cost/local.json");
const reuseStudy = read("bench/agent/body-reuse/linux-x64.json");
const readerPlots = readerCosts(readerStudy);
const reusePlots = bodyReuse(reuseStudy, readerStudy);
function checkBars(row, labels, values, unit) {
  const bars = row.split('<div class="bar ').slice(1);
  assert.equal(bars.length, labels.length);
  assert.equal(values.length, labels.length);
  for (const [index, label] of labels.entries()) {
    assert.ok(bars[index].includes("<span>" + label + "</span>"));
    assert.ok(bars[index].includes("<span>" + microseconds.format(values[index]) + " " + unit + "</span>"));
  }
}
assert.deepEqual(Object.keys(readerPlots), ["linux-x64", "linux-arm64", "check"]);
for (const [target, plot] of Object.entries(readerPlots)) {
  const rows = comparisonRows(plot, 9);
  for (const [i, name] of Object.keys(readerStudy.inputs).entries()) {
    const { before, reader, after } = readerStudy.results[name + "/" + target].median_ms;
    checkBars(rows[i], ["oil", "reader", "prior"], [after, reader, before], "ms");
    assert.ok(rows[i].includes((100 * (after / before - 1)).toFixed(2) + "% vs prior"));
    assert.ok(rows[i].includes((100 * (after / reader - 1)).toFixed(2) + "% vs reader"));
  }
}
assert.match(readerPlots["linux-x64"], /-16\.43% vs prior · -9\.70% vs reader/);
assert.match(readerPlots.check, /-1\.95% vs prior · \+0\.57% vs reader \(uncertain\)/);
assert.equal(Object.values(readerPlots).join("").split("(uncertain)").length, 2);
for (const mutate of [
  s => s.candidate = s.baseline,
  s => s.compilers.reader.sha256 = s.compilers.after.sha256,
  s => s.compilers.before.source_sha256 = s.compilers.after.source_sha256,
  s => s.inputs.named["linux-arm64"].sha256 = s.inputs.oil["linux-arm64"].sha256,
  s => s.inputs.router.imports.pop(),
  s => s.inputs.oawk.report.imageBytes++,
  s => delete s.results["mixed/check"],
  s => s.results["oil/check"].samples_ns.reader.pop(),
  s => s.results["ojq/linux-x64"].median_ms.after++,
  s => s.results["oil/linux-arm64"].reader_minus_before.wins++,
  s => s.results["crowded/check"].after_minus_before = null,
  s => s.results["router/check"].after_minus_reader.interval_95_ms[0] = 1,
]) {
  const damaged = structuredClone(readerStudy);
  mutate(damaged);
  assert.throws(() => readerCosts(damaged));
}
const reusePhases = ["cold", "repeat", "edit", "resize", "error", "repair"];
assert.deepEqual(Object.keys(reusePlots), ["total", ...reusePhases]);
for (const [stage, html] of Object.entries(reusePlots)) {
  const rows = comparisonRows(html, 4);
  for (const [i, name] of ["smoke", "distance", "opaste", "packet"].entries()) {
    const series = ["after", "before", "fresh"].map(side =>
      reuseStudy.samples_ns[name][side].slice(2).map(row =>
        stage === "total" ? row.reduce((a, b) => a + b) : row[reusePhases.indexOf(stage)]));
    const sorted = times => [...times].sort((a, b) => a - b);
    checkBars(rows[i], ["ocheck", "prior", "oil"], series.map(s => sorted(s)[30] / 1000), "µs");
    const changes = sorted(series[0].map((n, j) => 100 * (n / series[1][j] - 1)));
    assert.ok(rows[i].includes(changes[30].toFixed(1) + "%"));
    assert.equal(rows[i].includes(" · uncertain"), changes[22] <= 0 && changes[38] >= 0);
  }
}
assert.match(reusePlots.edit, /Levenshtein · 11\/12 skipped<small class="comparison ahead">-70\.7%/);
assert.match(reusePlots.edit, /Packet decoder · 0\/4 skipped<small class="comparison behind">\+7\.1%/);
assert.match(reusePlots.repeat, /opaste · 28\/28 skipped/);
assert.match(reusePlots.error, /\+38\.4%/);
for (const phase of ["cold", "resize", "repair"])
  assert.equal(reusePlots[phase].split('class="comparison behind"').length - 1, 4);
const reuseWarm = structuredClone(reuseStudy);
reuseWarm.samples_ns.distance.after[0].fill(1);
assert.deepEqual(bodyReuse(reuseWarm, readerStudy), reusePlots);
for (const mutate of [
  s => s.inputs.revisions.after = s.inputs.revisions.before,
  s => s.binaries.fresh = s.binaries["check-before"],
  s => s.inputs.sha256.after["bootstrap/oil.oil"] = s.binaries.fresh,
  s => s.inputs.frames.distance.edit.skipped++,
  s => s.inputs.frames.packet.resize.bytes++,
  s => s.inputs.frames.smoke.repair.sha256 = s.inputs.frames.smoke.cold.sha256,
  s => s.fresh_json.opaste[4] = s.fresh_json.smoke[4].replace("unknown function", "other"),
  s => s.fresh_json.distance[5] = s.fresh_json.distance[0],
  s => s.order[0][1] = s.order[0][0],
  s => s.samples_ns.packet.fresh.pop(),
  s => s.samples_ns.distance.before[0].pop(),
  s => s.samples_ns.smoke.after[61][3] = -1,
]) {
  const damaged = structuredClone(reuseStudy);
  mutate(damaged);
  assert.throws(() => bodyReuse(damaged, readerStudy));
}
ordered.compilers.before.sha256 = "wrong";
assert.throws(() => compilerScaling(ordered, true));
const timings = compiler(read("bench/results/compiler.json"));
assert.equal(timings.split('class="trace panel"').length - 1, 4);
assert.equal(timings.split("data-ms=").length - 1, 104);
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
import { signedPlots } from "../site/signed.mjs";

// Keep the browser payload bounded and check each derived value against the
// measured pairs independently of the Python checker used for site generation.
const reportData = execFileSync("python3", ["-B", "-m", "scripts.signed_cost"]);
assert.ok(reportData.length < 53000);
const reviewData = JSON.parse(reportData);
const studies = signedPlots(reviewData);
const reviewPlots = studies.earlier;
const reviewFull = read("bench/agent/signed-cost/raw.json");
const reviewSteps = read("bench/agent/signed-cost/steps.json");
const reviewFields = { focus: 6, "tools-x64": 8, "tools-arm64": 8,
  "generated-x64": 9, "generated-arm64": 9, steps: 12, signed: 4 };
assert.deepEqual(Object.keys(reviewPlots).sort(), Object.keys(reviewFields).sort());
const reviewRows = Object.entries(reviewFields).flatMap(([id, count]) =>
  comparisonRows(reviewPlots[id], count));
assert.equal(reviewRows.length, 56); // Three full-run cases appear alongside the repeats too.
function verifyBuildRows(summary, results, rows, prior, runs = 201) {
  const [lo, mid, hi] = runs === 201 ? [86, 100, 114] : [22, 30, 38];
  for (const [job, { before, after }] of Object.entries(results)) {
    const a = after.build.samples_ns, b = before.build.samples_ns;
    assert.equal(a.length, runs);
    assert.equal(b.length, runs);
    const ascending = (a, b) => a - b;
    const pct = a.map((ns, i) => 100 * (ns - b[i]) / b[i]).sort(ascending);
    const losses = a.filter((n, i) => n > b[i]).length;
    const first = [...b].sort(ascending)[mid] / 1e6;
    const last = [...a].sort(ascending)[mid] / 1e6;
    assert.deepEqual(summary[job], { before_ms: first, after_ms: last,
      paired_median_pct: pct[mid], interval_95_pct: [pct[lo], pct[hi]], losses });
    const row = rows.find(text => text.includes(microseconds.format(first) + " ms") &&
      text.includes(microseconds.format(last) + " ms") && text.includes(pct[mid].toFixed(2) + "%"));
    assert.ok(row, "Missing signed-cost graph " + job);
    assert.ok(row.includes('class="bar oil"><span>oil</span>'));
    assert.ok(row.includes('class="bar earlier"><span>' + prior + '</span>'));
    const [, newer, older] = row.split('<div class="bar ');
    assert.ok(newer.includes(microseconds.format(last) + " ms"));
    assert.ok(older.includes(microseconds.format(first) + " ms"));
    assert.ok(row.includes("[" + pct[lo].toFixed(2) + ", " + pct[hi].toFixed(2) + "]"));
    assert.ok(row.includes(" · " + losses + " loss"));
    assert.equal(row.includes(" · flagged"), pct[lo] > 5);
    assert.equal(row.includes(" · uncertain"), pct[lo] <= 0 && pct[hi] >= 0);
  }
}
for (const [suite, { results }] of [["default", reviewFull.default],
  ["signed", reviewFull.signed], ["steps", reviewSteps.steps]]) {
  assert.deepEqual(Object.keys(reviewData[suite]), Object.keys(results));
  verifyBuildRows(reviewData[suite], results, reviewRows, "prior");
}
assert.deepEqual(Object.keys(studies).sort(),
  ["1462112e", "15cafea7", "earlier", "first-1462112e", "first-15cafea7", "records-1462112e", "records-15cafea7"]);
function checkCombined(recoveryRaw, combined, prefix, totals) {
  assert.equal(combined.candidate, recoveryRaw.candidate);
  assert.equal(combined.runs, recoveryRaw.runs);
  assert.deepEqual(combined.pairs, recoveryRaw.pairs);
  assert.deepEqual(Object.keys(combined.results), Object.keys(recoveryRaw.results));
  for (const [label, losses] of totals) {
    const views = studies[prefix + label];
    const records = Object.entries(recoveryRaw.results).filter(([key]) => key.startsWith(label + "/"));
    assert.equal(records.length, 34);
    assert.equal(records.reduce((n, [key]) => n + combined.results[key].losses, 0), losses);
    assert.deepEqual(Object.keys(views).sort(), ["generated-arm64", "generated-x64", "tools-arm64", "tools-x64"]);
    for (const [name, html] of Object.entries(views)) {
      const [kind, arch] = name.split("-");
      const rows = comparisonRows(html, workloads[kind].length);
      for (const [index, workload] of workloads[kind].entries()) {
        const key = label + "/" + workload + "/linux-" + arch;
        verifyBuildRows(combined.results, { [key]: recoveryRaw.results[key] }, [rows[index]], label, combined.runs);
      }
    }
  }
}
checkCombined(read("bench/agent/recovery/record-checks-first.json"), reviewData.first, "first-",
  [["1462112e", 719], ["15cafea7", 91]]);
checkCombined(read("bench/agent/recovery/raw.json"), reviewData.recovery, "",
  [["1462112e", 1281], ["15cafea7", 275]]);
checkCombined(read("bench/agent/recovery/record-checks.json"), reviewData.records, "records-",
  [["1462112e", 354], ["15cafea7", 81]]);
assert.match(studies["1462112e"]["generated-x64"], /\+0\.27% \[0\.05, 0\.64\]/);
assert.match(studies["1462112e"]["generated-arm64"], /\+0\.26% \[0\.02, 0\.54\]/);
assert.equal(studies["1462112e"]["tools-arm64"].split(" · uncertain").length - 1, 2);
assert.match(studies["15cafea7"]["generated-x64"], /-9\.13%/);
assert.match(studies["15cafea7"]["generated-arm64"], /-3\.23%/);
assert.match(reviewPlots.focus, /\+6\.65% \[6\.42, 6\.88\] · flagged · 197 losses/);
assert.match(reviewPlots.focus, /\+7\.21% \[6\.80, 7\.51\] · flagged · 192 losses/);
assert.match(reviewPlots.focus, /\+4\.99% \[4\.87, 5\.17\] · \d+ losses/);
assert.match(reviewPlots.focus, /\+5\.64% \[5\.21, 5\.85\] · flagged/);
assert.equal(reviewPlots.signed.split(" · uncertain").length - 1, 2);
assert.match(reviewPlots.steps, /Signed integers · ae9e60ee → 8d822e80/);
const boundary = structuredClone(reviewData);
const limits = boundary.default["deep_chain-forward/linux-x64"].interval_95_pct;
limits[0] = 5;
assert.doesNotMatch(signedPlots(boundary).earlier["generated-x64"], / · flagged/);
limits[0] = 5.00001;
assert.match(signedPlots(boundary).earlier["generated-x64"], /\[5\.00, 6\.88\] · flagged/);
for (const change of [
  s => s.runs--,
  s => delete s.default["ojq/linux-arm64"],
  s => delete s.steps["repeat/deep_chain/linux-x64"],
  s => s.steps["7347f6fd/fanout-forward/linux-x64"].before_ms = 0,
  s => s.signed["guards/linux-x64"].losses = 202,
  s => s.default["oil/linux-x64"].interval_95_pct.reverse(),
  s => s.first.runs = 201,
  s => s.first.results["1462112e/ofd/linux-x64"].losses = 62,
  s => s.records.candidate = s.recovery.candidate,
  s => s.records.pairs["15cafea7"] = s.recovery.pairs["15cafea7"],
  s => delete s.records.results["1462112e/records/linux-arm64"],
  s => s.records.results["1462112e/ofd/linux-x64"].losses = -1,
  s => s.recovery.candidate = "1e15b7d9",
  s => s.recovery.pairs["1462112e"][0] = s.recovery.pairs["15cafea7"][0],
  s => s.recovery.pairs["15cafea7"].reverse(),
  s => delete s.recovery.results["15cafea7/oil/linux-x64"],
  s => s.recovery.results["1462112e/ofd/linux-arm64"].interval_95_pct.reverse(),
]) {
  const damaged = structuredClone(reviewData);
  change(damaged);
  assert.throws(() => signedPlots(damaged));
}
import { series } from "../site/charts.mjs";
const paired = JSON.parse(
  execFileSync("python3", ["bench/series.py", "--json"], { encoding: "utf8" }),
);
const rounds = series(paired);
assert.equal(rounds.split("<li>").length - 1, 11);
assert.equal(rounds.split("--wins:").length - 1, 66);
assert.doesNotMatch(rounds, /NaN|undefined|Infinity/);
for (const { oil, rival, batches } of paired.comparisons) {
  const wins = batches.reduce((sum, { paired }) => sum + paired.wins, 0);
  assert.ok(rounds.includes("<code>" + oil + "</code>"));
  const name = rival === "awk" ? "gawk" : rival;
  assert.ok(rounds.includes(`<span>${name}</span><b>${wins}/93</b>`));
}
const incomplete = structuredClone(paired);
incomplete.comparisons.pop();
assert.throws(() => series(incomplete), /Missing comparison/);
const tied = structuredClone(paired);
tied.comparisons[0].batches[0].paired = { wins: 0, ties: 31, losses: 0 };
assert.match(series(tied), /--wins:0%" title="Run 1 · 0\/31"/);
const corrupt = structuredClone(paired);
corrupt.comparisons[0].batches[0].paired.losses++;
assert.throws(() => series(corrupt), /Invalid paired rounds/);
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
assert.match(filtered, /Oil · .*Blood/);
assert.doesNotMatch(filtered, /ogrep/);
import { chartCsv } from "../site/charts.mjs";
for (const name of [
  "previous-run2",
  "previous-run1",
  "previous-41df415-1",
  "previous-41df415-2",
  "previous-41df415-3",
  "previous-cli",
  "previous-commands",
]) {
  const priorCli = read("bench/results/" + name + ".json");
  for (const [key, row] of Object.entries(cli.results)) {
    assert.equal(row.sha256, priorCli.results[key].sha256);
    for (const [id, tool] of Object.entries(row.tools)) {
      const prior = priorCli.results[key].tools[id];
      assert.deepEqual(tool.command, prior.command);
      if (name.startsWith("previous-run")) {
        assert.equal(tool.executable_sha256, prior.executable_sha256);
      }
    }
  }
}
// Derive winners from controlled inputs. The published studies are allowed to change.
const controlled = structuredClone(cli.results);
for (const row of Object.values(controlled)) {
  const blood = Object.keys(row.tools).find((id) => id.startsWith("b"));
  row.tools.oil.median[0] = row.tools[blood].median[0];
}
controlled.names.tools.oil.median[0] *= 3;
controlled.paths.tools.oil.median[0] /= 2;
const loss = laboratory(controlled, 0, false, true, "all", "blood");
assert.match(loss, /3× Blood/);
assert.match(loss, /JSON names/);
assert.doesNotMatch(loss, /JSON paths/);
assert.match(laboratory(controlled, 0, false, false, "ojq"), /50% below Blood/);
assert.equal(laboratory(controlled, 0, true, false, "ogrep", "blood"), "");
for (const role of ["oil", "blood", "native"]) {
  assert.equal(loss.split('class="bar ' + role + '"').length - 1, 1);
}
const csv = chartCsv(controlled, 0, "all", "blood", false).trim().split("\r\n");
assert.equal(csv.length, 4);
assert.match(
  csv[1],
  /^"names","JSON names","ojq","oil","Wall time \(ms\)","ms","median",.+,"31"$/,
);
assert.match(csv[2], /"bjq","blood"/);
assert.match(csv[3], /"jq","native"/);
const close = structuredClone(controlled.apparent);
close.tools.oil.median[0] = 10;
close.tools.bdu.median[0] = 11;
close.tools.du.median[0] = 9;
const disk = { apparent: close };
assert.equal(laboratory(disk, 0, false, false, "odu", "blood"), "");
assert.match(laboratory(disk, 0, false, false, "odu", "native"), /Apparent bytes/);
assert.equal(chartCsv(disk, 0, "odu", "native", false).trim().split("\r\n").length, 4);
close.tools.du.median[0] = 10;
assert.equal(laboratory(disk, 0, false, false, "odu", "native"), "");
for (const m of metrics.keys()) {
  const runs = chartCsv(cli.results, m, "oawk", false, true)
    .trim()
    .split("\r\n");
  assert.equal(runs.length, 1 + 6 * (m === 3 ? 1 : cli.environment.runs + 1));
  assert.ok(runs[1].includes('"' + ["ms", "ms", "MiB", "KiB"][m] + '"'));
  assert.ok(runs.some((s) => s.includes('"gawk","native"')));
}

import { suites, requestedStudy } from "../site/studies.mjs";
assert.equal(suites.length, 72);
assert.equal(suites[0].id, "pure");
assert.equal(suites[requestedStudy("?suite=hosted-serial-3")].file, "./previous-41df415-3.json");
assert.equal(suites[requestedStudy("?suite=general")].source, "d3b55c5d41b32c88ec952212bc3390188cb479b9/tools");
for (const key of ["label", "id", "file"])
  assert.equal(new Set(suites.map((s) => s[key])).size, suites.length);
assert.equal(suites.filter(({ id }) => id.startsWith("pure")).length, 39);
assert.equal(suites[requestedStudy("?suite=pure-run-1")].file, "./freestanding-values-1.json");
assert.equal(suites[requestedStudy("?suite=pure-generics-2")].file, "./freestanding-generics-2.json");
assert.equal(suites[requestedStudy("?suite=pure-recovery-1")].file, "./freestanding-recovery-1.json");
assert.equal(suites[requestedStudy("?suite=pure-recovery-3")].file, "./freestanding-recovery-3.json");
assert.equal(suites[requestedStudy("?suite=pure-arrays-1")].file, "./freestanding-arrays-1.json");
assert.equal(suites[requestedStudy("?suite=pure-arrays-3")].source, "caa5c3639a8efce0195747da5e53b15411227d4c/bootstrap/tools");
assert.equal(suites[0].source, "7dd04cad7318c5789fb9fa8763a666827aab6c29/bootstrap/tools");
assert.equal(suites[requestedStudy("?suite=pure-spans-1")].file, "./freestanding-spans-1.json");
const latestPipes = read("bench/results/streams.json");
const latestPure = read("bench/results/freestanding.json");
const matchedReport = read("bench/updates/commands-8d822e8.json");
const matched = commandBuilds(matchedReport, projects, followup, latestPure);
const peerRows = comparisonRows(matched.peers, 5);
const versionRows = comparisonRows(matched.changes, 5);
assert.equal(matched.ahead, 5);
assert.equal(matched.peers.split('class="comparison ahead"').length - 1, 10);
assert.equal(matched.changes.split('class="comparison uncertain"').length - 1, 5);
for (const [i, name] of ["ofd", "ogrep", "oawk", "ojq", "odu"].entries()) {
  const { tools, blood, native } = matchedReport.results[name];
  assert.equal(blood, "b" + name.slice(1));
  assert.equal(tools.before.executable_sha256, followup.results[name].tools.after.executable_sha256);
  assert.ok(peerRows[i].includes('class="bar blood"><span>' + blood + "</span>"));
  assert.ok(peerRows[i].includes('class="bar native"><span>' + native + "</span>"));
  checkBars(peerRows[i], [name, blood, native], [tools.after, tools[blood], tools[native]].map(t => t.median_ms), "ms");
  for (const peer of [native, blood]) {
    const deltas = tools.after.samples_ns.map((n, j) => n - tools[peer].samples_ns[j]).sort((a, b) => a - b);
    assert.equal(deltas.length, 61);
    assert.ok(deltas[38] < 0);
    const gap = (100 * (1 - tools.after.median_ms / tools[peer].median_ms)).toFixed(1);
    assert.ok(peerRows[i].includes(gap + "% below " + peer));
  }
  const pct = 100 * (tools.after.median_ms / tools.before.median_ms - 1);
  assert.ok(versionRows[i].includes(pct.toFixed(1) + "% · uncertain"));
  assert.ok(versionRows[i].includes('<span>ea3d089</span>'));
}
// An uncertain gap to either peer must remove the workload from the headline.
const oneTie = structuredClone(matchedReport);
const duTools = oneTie.results.odu.tools;
duTools.du.samples_ns = [...duTools.after.samples_ns];
duTools.du.median_ms = duTools.after.median_ms;
const tiedPeers = commandBuilds(oneTie, projects, followup, latestPure);
assert.equal(tiedPeers.ahead, 4);
assert.match(tiedPeers.peers, /Tied with du · uncertain/);
assert.match(tiedPeers.peers, /12\.1% below bdu/);
for (const mutate of [
  s => s.revisions.before = commands.revisions.after,
  s => s.revisions.after = followup.revisions.after,
  s => s.compilers.before.compiler_sha256 = s.compilers.after.compiler_sha256,
  s => s.inputs.table.sha256 = s.inputs.events.sha256,
  s => s.results.ogrep.output_bytes++,
  s => delete s.results.ofd.tools.bfd,
  s => s.results.ojq.tools.bjq.command[1] = ".other",
  s => s.results.odu.tools.bdu.command.pop(),
  s => s.results.ogrep.tools.bgrep.executable_sha256 = s.results.ogrep.tools.rg.executable_sha256,
  s => s.results.oawk.tools.awk.executable_bytes++,
  s => s.order[0].splice(0, 2, "ogrep/rg", "ogrep/after"),
  s => s.order[0].splice(1, 2, "ogrep/rg", "ogrep/after"),
  s => s.results.ofd.tools.after.samples_ns.pop(),
  s => s.results.odata = s.results.odu,
  s => s.results.ogrep.paired_after_minus_before.interval_95_ms[1] = -1,
  (_, pins) => pins.results.names.tools.bjq.executable_sha256 = "wrong",
]) {
  const damaged = structuredClone(matchedReport), pins = structuredClone(latestPure);
  mutate(damaged, pins);
  assert.throws(() => commandBuilds(damaged, projects, followup, pins));
}
// Recompute every plotted median directly from the timed rounds. The
// studies have different workloads, round counts and reference tools.
import { commandInputs } from "../scripts/inputs.mjs";
import { inputPlots } from "../site/inputs.mjs";
const inputs = commandInputs();
const inputCharts = inputPlots(JSON.parse(JSON.stringify(inputs)));
const commandPage = readFileSync("site/index.html", "utf8");
const groupKeys = ["unfiltered", "grouped", "field", "many_keys", "delimited", "nested", "wide",
  "records", "long", "all_match", "mixed_branches", "packed"];
const lookupKeys = [
  ...groupKeys, "count_records", "counter", "counter_map", "sum_map", "key_4_16", "key_4_1024",
  "key_16_16", "key_16_1024", "key_64_16", "key_64_1024", "value_unsigned", "value_signed",
  "value_decimal", "length_4_use_1", "length_4_use_2", "length_16_use_1", "length_16_use_2",
  "length_64_use_1", "length_64_use_2",
];
const orderingKeys = [
  "ids", "wide", "prices", "exponents", "scores", "paths", "hashes", "entries",
  "stable", "large", "precision",
];
const directComparisons = [
  "equality", "fields", "threshold", "diff", "match", "nested", "joined", "iterator", "self",
];
const compareKeys = [
  ...directComparisons, "control", "multikey", "identity", "literal", "length", "first", "projection",
  ...orderingKeys,
];
const regexKeys = [
  "mixed_totals", "branches_totals", "shared_totals", "nullable_totals", "group_totals",
  "branches", "shared", "tail", "prefix", "empty", "class", "allanchors", "case", "disagree",
  "any_suffix", "rare", "word", "dense", "dynamic", ...lookupKeys,
];
const repeatKeys = [
  "mixed_totals", "branches_totals", "shared_totals", "unfiltered", "grouped", "field", "many_keys",
  "delimited", "nested", "wide", "records", "long", "branches", "value_decimal", "length_64_use_1", "packed",
];
const scannerKeys = [
  "decimalpairs", "textpairs", "escpairs", "boolpairs", "longpairs", "numbers", "csv", "whitespace",
];
// Only one view is selected in each group. The two nested groups open on the latest study.
const inputArea = commandPage.split('id="inputs-run-view"')[1].split('id="inputs-status"')[0];
const selectedInputs = [...inputArea.matchAll(/<button id="(\w+)-inputs" [^>]*aria-pressed="true"/g)];
assert.deepEqual(selectedInputs.map(m => m[1]), ["radix", "grouped", "scan"]);
for (const [, id, view, pressed] of inputArea.matchAll(
  /<button id="(\w+)-inputs" aria-controls="([^"]+)" aria-pressed="(\w+)"/g)) {
  assert.equal(view, id + "-inputs-view");
  assert.equal(inputArea.split('id="' + view + '"').length, 2);
  const hidden = inputArea.split('id="' + view + '"')[1].split(">")[0].includes("hidden");
  assert.equal(hidden, pressed === "false", id);
}
// A repeated query can have the same arguments and binary but different
// timings. Validate all three bars from the single three-way sample.
const freshPin = "8a8e14486321832d6f26eef0e42f75a6a64e621a";
const search = read("bench/updates/ogrep-blood/samples.json");
const priorSearch = read("bench/updates/ogrep-occurrences/samples.json");
const searchPanel = commandPage.split('id="search-inputs-view"')[1].split('id="search-results"')[0];
assert.ok(searchPanel.includes("https://github.com/nearbycoder/oil/blob/" + freshPin +
  "/bench/updates/ogrep-blood/samples.json"));
for (const revision of [search.pins.source_revision, search.pins.compiler_revision])
  assert.ok(searchPanel.includes(revision.slice(0, 8)));
assert.equal(search.executables.ogrep.sha256, priorSearch.build.executables.after.sha256);
assert.equal(search.executables.bgrep.sha256, matchedReport.results.ogrep.tools.bgrep.executable_sha256);
assert.equal(search.executables.rg.sha256, priorSearch.build.executables.rg.sha256);
assert.deepEqual(search.common_flags, ["--no-config", "-j1"]);
assert.equal(search.runs, 51);
assert.equal(search.warmups, 2);
const queries = [
  "1009/-Fo/fn", "17/-Fo/fn", "2/-Fo/fn", "1009/--count-matches/fn",
  "17/--count-matches/fn", "2/--count-matches/fn", "1009/--count-matches/offset_Z",
  "1009/--count-matches/xy", "1009/-Foc/Z", "1009/--count-matches/Xet",
];
assert.deepEqual(Object.keys(search.cases).sort(), [...queries].sort());
assert.doesNotMatch(inputCharts.search, /baseline|bar earlier|uncertain/);
assert.ok(JSON.stringify(inputs.search).length < queries.length * 160);
const searchRows = comparisonRows(inputCharts.search, queries.length);
for (const [i, key] of queries.entries()) {
  const trial = search.cases[key];
  const row = searchRows[i];
  for (const field of ["args", "input_sha256", "stdout_sha256", "status"])
    assert.deepEqual(trial[field], priorSearch.cases[key][field]);
  assert.equal(trial.status, i < 6 ? 0 : 1);
  assert.equal(trial.samples_ns.length, search.runs);
  const tools = ["ogrep", "bgrep", "rg"];
  for (const round of trial.samples_ns) {
    assert.deepEqual(Object.keys(round).sort(), [...tools].sort());
    assert.ok(round.ogrep < round.bgrep && round.ogrep < round.rg);
  }
  const ms = tools.map(t => trial.samples_ns.map(r => r[t]).sort((a, b) => a - b)[25] / 1e6);
  checkBars(row, tools, ms, "ms");
  assert.deepEqual([...row.matchAll(/class="bar (\w+)"/g)].map(m => m[1]), ["oil", "blood", "native"]);
  for (const j of [1, 2]) assert.ok(row.includes(
    (100 * (ms[0] / ms[j] - 1)).toFixed(1) + "% vs " + tools[j]));
  const args = trial.args.map(a => a === "fn " ? "'fn '" : a).join(" ");
  const stride = Number(trial.fixture).toLocaleString("en-US");
  assert.ok(row.startsWith("<strong>" + args + " · stride " + stride + "<svg"));
}
const priorInputs = {
  scan: read("bench/updates/ojq-compare/samples.json"),
  literals: read("bench/updates/oawk-starts/samples.json"),
  repeat: read("bench/updates/oawk-literals/samples.json"),
  compare: read("bench/updates/ojq-radix/samples.json"),
  starts: read("bench/updates/oawk-lookup/samples.json"),
  radix: read("bench/updates/ojq-order2/samples.json"),
  lookup: read("bench/updates/oawk-groups/samples.json"),
};
// The two CPU 11 pilots used the same CSV fixture and binaries but no peers.
// Their slowdowns are separate from the CPU 15 row's uncertain change.
function checkCsvPilots(raw, folder, panel, reports) {
  const pilots = read(folder + "csv-pilots.json");
  const main = raw.cases.csv;
  assert.ok(panel.includes(reports + "csv-pilots.json"));
  assert.ok(panel.includes("CPU " + pilots.meta.cpu));
  assert.ok(panel.includes("fell " + (100 * (1 - main.median_ms.after / main.median_ms.before)).toFixed(2) + "%"));
  assert.equal(pilots.meta.rounds, 21);
  assert.equal(pilots.meta.warmups, 3);
  assert.equal(pilots.meta.sha256.old, raw.build.executables.before.sha256);
  assert.equal(pilots.meta.sha256.final, raw.build.executables.after.sha256);
  assert.deepEqual([...pilots.suite.order].sort(), Object.keys(raw.cases).sort());
  assert.deepEqual(pilots.isolated.order, ["csv"]);
  for (const { csv } of [pilots.suite, pilots.isolated]) {
    assert.equal(csv.input_sha256, main.input_sha256);
    assert.equal(csv.stdout_sha256, main.output_sha256);
    assert.deepEqual(csv.args, main.args);
    assert.equal(csv.warmups_ns.length, 3);
    assert.equal(csv.samples_ns.length, 21);
    const median = tool => csv.samples_ns.map(r => r[tool]).sort((a, b) => a - b)[10];
    const increase = 100 * (median("final") / median("old") - 1);
    assert.ok(panel.includes(increase.toFixed(2) + "% longer"));
    assert.ok(csv.samples_ns.map(r => r.final - r.old).sort((a, b) => a - b)[5] > 0);
  }
}
for (const [id, oil, study, blood, native, runs, lo, keys] of [
  ["grouped", "oawk", "oawk-groups-next", "bawk", "gawk", 51, 18, [
    "group_totals", "nullable_totals", "branches_totals", "class", "case", "empty", "dense", "dynamic",
    "grouped", "unfiltered", "value_decimal", "packed",
  ]],
  ["scan", "ojq", "ojq-scan", "bjq", "jq", 31, 9, [...scannerKeys, ...compareKeys]],
  ["literals", "oawk", "oawk-literals", "bawk", "gawk", 51, 18, regexKeys],
  ["repeat", "oawk", "oawk-literals/repeat", "bawk", "gawk", 51, 18, repeatKeys],
  ["compare", "ojq", "ojq-compare", "bjq", "jq", 31, 9, compareKeys],
  ["starts", "oawk", "oawk-starts", "bawk", "gawk", 51, 18, regexKeys],
  ["radix", "ojq", "ojq-radix", "bjq", "jq", 51, 18, [
    "ids", "scores", "wide", "prices", "paths", "hashes", "large", "exponents", "precision",
    "entries", "stable", "equality", "projection",
  ]],
  ["ojq", "ojq", "ojq-order2", "bjq", "jq", 31, 9, [...orderingKeys, "equality", "projection"]],
  ["oawk", "oawk", "oawk-groups", "bawk", "gawk", 51, 18, groupKeys],
  ["occurrences", "ogrep", "ogrep-occurrences", null, "rg", 51, 18, [
    "1009/-Fo/fn", "17/-Fo/fn", "2/-Fo/fn", "1009/--count-matches/fn", "17/--count-matches/fn",
    "2/--count-matches/fn", "1009/-Fc/fn", "1009/-Fvc/fn", "1009/-Fc/xy", "1009/-Fc/offset_Z",
    "1009/-Fn/offset_Z", "1009/--count-matches/offset_Z", "1009/--count-matches/xy",
    "1009/-Foc/Z", "1009/-Fn/fn", "1009/--count-matches/Xet", "17/-Fc/fn", "17/-Fvc/fn",
    "2/-Fc/fn", "2/-Fvc/fn", "utf8/-Fc/needle",
  ]],
  ["lookup", "oawk", "oawk-lookup", "bawk", "gawk", 51, 18, lookupKeys],
]) {
  const folder = "bench/updates/" + study + "/";
  const raw = read(folder + "samples.json");
  assert.equal(inputs[id].study, study);
  assert.equal(raw.runs, runs);
  assert.equal(raw.warmups, 2);
  assert.ok(JSON.stringify(inputs[id]).length < keys.length * 160);
  assert.ok(commandPage.includes('id="' + id + '-inputs" aria-controls="' + id + '-inputs-view"'));
  const panel = commandPage.split('id="' + id + '-inputs-view"')[1].split('class="compact-charts"')[0];
  const original = id === oil;
  const latest = ["scan", "literals", "repeat"].includes(id);
  const predecessor = id === "starts" || id === "compare";
  const pin = id === "grouped" ? "8ff2bef9ef45af854713c65a7646124fe40e6b0c" :
    latest ? "2612dcffc09ad30f169a1f0255cec15030b7764b" :
    predecessor ? "39e64114e66b38bf1f9da4a2855fcb69fab2348f" : id === "radix" ? freshPin :
    original ? "fd10fa41b20c790112c8f0766184332342f66598" : "9081eeba7209ac5de2ce74989ffc85cea5987fde";
  const reports = "https://github.com/nearbycoder/oil/blob/" + pin + "/" + folder;
  assert.ok(panel.includes(reports + "samples.json"));
  if (id === "scan") checkCsvPilots(raw, folder, panel, reports);
  if (latest || predecessor || id === "grouped") {
    const method = reports.replace("/blob/", "/tree/").replace(/(?:\/repeat)?\/$/, "");
    assert.ok(panel.includes(method + '"'));
    assert.ok(panel.includes(runs + " rounds"));
    assert.ok(panel.includes("CPU " + (raw.core ?? raw.host.core)));
    assert.ok(panel.includes('id="' + id + '-results"'));
  }
  if (original) {
    assert.match(panel, /c4a08aab07568a1df8e7ccb795de5694ee0448f4/);
    assert.equal(raw.build.baseline ?? raw.build.revision, "c4a08aab07568a1df8e7ccb795de5694ee0448f4");
    assert.equal(raw.build.executables[blood].sha256, matchedReport.results[oil].tools[blood].executable_sha256);
  } else {
    const pins = read(folder + "manifest.json");
    assert.ok(panel.includes(reports + "manifest.json"));
    assert.doesNotMatch(panel, /c4a08aab/);
    for (const role of ["before", "after", "compiler"]) {
      const revision = pins.archives?.[role].revision ?? pins[role] ?? pins.before;
      assert.ok(panel.includes(revision.slice(0, 8)));
    }
    if (oil === "ojq") {
      assert.equal(raw.build.baseline, pins.before);
      assert.equal(raw.build.compiler_sha256, pins.compiler_files["seeds/oil-linux-x64"]);
      if (id === "compare" || id === "scan") assert.equal(raw.build.candidate, pins.after);
      const prior = priorInputs[id].build.executables;
      assert.deepEqual(raw.build.executables.before, prior.after);
      for (const peer of [blood, native])
        assert.deepEqual(raw.build.executables[peer], prior[peer]);
    } else if (id === "grouped") {
      for (const role of ["before", "after", "compiler"])
        assert.equal(raw.revisions[role], pins.archives[role].revision);
      assert.deepEqual(raw.build, pins.build);
      const trials = Object.values(raw.cases);
      for (const [peer, wins, total] of [["gawk", 4, 12], ["bawk", 3, 11]]) {
        const matched = trials.map(t => t.median_ms).filter(ms => ms[peer] != null);
        assert.equal(matched.length, total);
        assert.equal(matched.filter(ms => ms.after < ms[peer]).length, wins);
        assert.ok(panel.includes(wins + " of " + total));
      }
      for (const value of Object.values(raw.cases.group_totals.median_ms))
        assert.ok(panel.includes(value.toFixed(3) + " ms"));
    } else if (id === "occurrences") {
      assert.equal(raw.build.revision, pins.before);
      assert.match(panel, /no Blood timings/);
      assert.match(panel, /three of 141 extra untimed cases[^]*late NUL/);
      assert.doesNotMatch(inputCharts[id], /bar blood|bgrep/);
    } else {
      assert.equal(raw.revision, pins.measured_checkout);
      if (id !== "lookup") assert.equal(raw.revision, pins.archives.before.revision);
      const prior = priorInputs[id].build.executables ?? priorInputs[id].build;
      if (id === "repeat") assert.deepEqual(raw.build, prior);
      else assert.equal(raw.build.before.sha256, prior.after.sha256);
      for (const peer of [blood, native])
        assert.equal(raw.build[peer].sha256, prior[peer].sha256);
    }
  }
  // Repeated fixtures keep the same program, input and expected output.
  // Timings for every bar must still come from the new trial.
  const repeated = id === "repeat" ? repeatKeys : Object.keys(priorInputs[id]?.cases ?? {});
  for (const key of repeated) {
    const previous = priorInputs[id].cases[key];
    const trial = raw.cases[key];
    assert.deepEqual(trial.args, previous.args);
    assert.equal(trial.input_sha256, previous.input_sha256);
    if (oil === "ojq") assert.equal(trial.output_sha256, previous.output_sha256);
    else assert.equal(trial.expected, previous.expected ?? previous.expected_stdout);
  }
  assert.deepEqual(Object.keys(raw.cases).sort(), [...keys].sort());
  const rows = comparisonRows(inputCharts[id], keys.length);
  for (const [i, key] of keys.entries()) {
    const trial = raw.cases[key];
    const samples = trial.samples_ns;
    assert.equal(samples.length, runs);
    assert.equal(trial.warmups_ns.length, raw.warmups);
    if (id === "occurrences") {
      const args = trial.args.map(a => a === "fn " ? "'fn '" : a).join(" ");
      const stride = trial.fixture === "utf8" ? "UTF-8" : "stride " + Number(trial.fixture).toLocaleString("en-US");
      assert.ok(rows[i].startsWith("<strong>" + args + " · " + stride + "<svg"));
    }
    const syntaxError = oil === "oawk" && key === "nested";
    const wrongOutput = oil === "oawk" && (key === "case" || key === "word");
    const excluded = syntaxError || wrongOutput;
    const peers = !blood || excluded ? [native] : [blood, native];
    if (excluded) {
      if (syntaxError) {
        assert.match(trial.bawk_skip.stderr ?? trial.bawk_skip, /bawk: syntax error/);
        assert.match(rows[i], /Nested arrays.*bawk rejected the syntax · no timing/);
      } else {
        assert.equal(trial.bawk_skip.status, 0);
        assert.notEqual(trial.bawk_skip.stdout, trial.expected);
        assert.match(rows[i], /bawk output differed · no timing/);
      }
      assert.doesNotMatch(rows[i], /class="bar blood"/);
    } else {
      if (blood) assert.equal(trial[blood + "_skip"], oil === "oawk" && !original ? undefined : null);
      assert.doesNotMatch(rows[i], /no timing/);
    }
    const tools = ["after", "before", ...peers];
    for (const round of [...trial.warmups_ns, ...samples])
      assert.deepEqual(Object.keys(round).sort(), [...tools].sort());
    const medians = tools.map(tool =>
      samples.map(r => r[tool]).sort((a, b) => a - b)[Math.floor(runs / 2)] / 1e6);
    const compact = inputs[id].cases[key];
    assert.deepEqual(compact.median_ms, Object.fromEntries(tools.map((t, j) => [t, medians[j]])));
    checkBars(rows[i], [oil, "baseline", ...peers], medians, "ms");
    assert.deepEqual([...rows[i].matchAll(/class="bar (\w+)"/g)].map(m => m[1]),
      peers.length === 1 ? ["oil", "earlier", "native"] : ["oil", "earlier", "blood", "native"]);
    const differences = samples.map(r => r.after - r.before).sort((a, b) => a - b);
    // Recover integer nanoseconds even if the runner subtracted floating-point milliseconds.
    const low = differences[lo], high = differences[runs - 1 - lo];
    assert.deepEqual(compact.interval_95_ms.map(ms => Math.round(ms * 1e6)), [low, high]);
    const uncertain = low <= 0 && high >= 0;
    const tone = uncertain ? "uncertain" : low > 0 ? "behind" : "ahead";
    if (latest && !uncertain) assert.equal(tone, "ahead", study + "/" + key);
    if (id === "grouped") {
      const slower = ["empty", "branches_totals", "value_decimal", "dynamic"];
      assert.equal(tone, slower.includes(key) ? "behind" :
        ["packed", "unfiltered"].includes(key) ? "uncertain" : "ahead");
    } else if (id === "scan") {
      assert.equal(uncertain, ["escpairs", "boolpairs", "longpairs", "csv", "projection",
        "ids", "scores", "wide", "prices"].includes(key));
      if (directComparisons.includes(key)) assert.ok(samples.every(r => r.jq < r.after && r.bjq < r.after));
    } else if (id === "literals" || id === "repeat") {
      assert.equal(uncertain, key === "case" || key === "packed");
      if (key === "branches_totals") {
        for (const ms of medians.slice(0, 2)) assert.ok(panel.includes(ms.toFixed(2) + " ms"));
        if (id === "literals") assert.ok(samples.every(r => r.bawk < r.after && r.after < r.gawk));
      }
    } else if (id === "compare") {
      const direct = directComparisons.includes(key);
      assert.equal(uncertain, !direct && key !== "literal");
      if (direct) assert.ok(samples.every(r => r.after < r.before && r.jq < r.after && r.bjq < r.after));
    } else if (id === "starts") {
      assert.equal(uncertain, ["packed", "delimited", "counter"].includes(key));
      if (key === "mixed_totals")
        assert.ok(samples.every(r => r.after < r.before && r.after < r.bawk && r.after < r.gawk));
    } else if (id === "radix") {
      assert.equal(uncertain, ["large", "exponents", "precision", "entries", "stable", "projection"].includes(key));
    } else if (id !== "occurrences") assert.equal(uncertain, key === "equality" || key === "packed");
    const digits = id === "radix" && key === "exponents" ? 3 :
      (id === "radix" && key === "stable") || (id === "literals" && key === "packed") ? 2 : 1;
    const pct = (medians[0] > medians[1] ? "+" : "") + (100 * (medians[0] / medians[1] - 1)).toFixed(digits);
    assert.ok(rows[i].includes('<small class="comparison ' + tone + '">' + pct +
      "% vs baseline" + (uncertain ? " · uncertain" : "") + "</small>"), study + "/" + key);
    // Only the baseline comparison and, if needed, an exclusion belong here.
    assert.equal(rows[i].split('<small class="comparison ').length - 1, excluded ? 2 : 1);
    assert.doesNotMatch(rows[i], /above|below|Tied with|gap uncertain/);
  }
}
assert.doesNotMatch(inputCharts.radix, /[+-]0\.0%/);
assert.match(inputCharts.radix, /<h4>Controls<\/h4>.*Structural equality.*Packed projection/);
assert.equal(inputCharts.occurrences.split('class="comparison uncertain"').length - 1, 11);
assert.match(inputCharts.lookup, /64-byte first field · use field 1.*64-byte first field · use field 2/);
assert.match(inputCharts.ojq, /<h4>Controls<\/h4>.*Structural equality.*Packed projection/);
assert.match(inputCharts.oawk, /<h4>Control<\/h4>.*Packed sum/);
assert.match(inputCharts.scan, /<h4>Scanner inputs<\/h4>.*5,000 nested job records as CSV.*<h4>Single-value comparisons<\/h4>/);
assert.match(inputCharts.literals, /32 near misses per line/);
assert.match(inputCharts.repeat, /Packed sum.*\+1\.4% vs baseline · uncertain/);
for (const mutate of [
  s => s.grouped.cases.case.median_ms.bawk = 1,
  s => delete s.grouped.cases.dense,
  s => delete s.grouped.cases.class.median_ms.bawk,
  s => s.literals = s.starts,
  s => s.starts = s.literals,
  s => s.literals.cases.word.median_ms.bawk = 1,
  s => s.literals.cases.case.median_ms.bawk = 1,
  s => s.literals.cases.branches_totals.interval_95_ms.reverse(),
  s => s.repeat.cases = s.literals.cases,
  s => s.repeat.cases.nested.median_ms.bawk = 1,
  s => delete s.repeat.cases.packed.median_ms.gawk,
  s => s.scan.runs = 21,
  s => delete s.scan.cases.csv,
  s => s.scan.cases.csv.interval_95_ms.pop(),
  s => delete s.scan.cases.longpairs.median_ms.bjq,
  s => s.starts = s.lookup,
  s => s.starts.runs--,
  s => delete s.starts.cases.dynamic,
  s => s.starts.cases.nested.median_ms.bawk = 1,
  s => s.starts.cases.case.median_ms.bawk = 1,
  s => s.starts.cases.word.median_ms.bawk = 1,
  s => delete s.starts.cases.mixed_totals.median_ms.bawk,
  s => s.starts.cases.shared.interval_95_ms.reverse(),
  s => s.compare = s.radix,
  s => s.compare.runs++,
  s => delete s.compare.cases.literal,
  s => delete s.compare.cases.nested.median_ms.bjq,
  s => s.compare.cases.self.median_ms.jq = 0,
  s => s.compare.cases.fields.median_ms.before = null,
  s => s.compare.cases.length.interval_95_ms.pop(),
  s => s.compare.cases.joined.interval_95_ms[0] = NaN,
  s => s.ojq.runs--,
  s => delete s.ojq.cases.equality,
  s => delete s.oawk.cases.packed.median_ms.gawk,
  s => delete s.ojq.cases.prices.median_ms.bjq,
  s => s.oawk.cases.nested.median_ms.bawk = 1,
  s => s.ojq.cases.stable.median_ms.after = null,
  s => s.oawk.cases.wide.interval_95_ms.reverse(),
  s => s.occurrences.cases["17/-Fo/fn"].median_ms.bgrep = 1,
  s => delete s.occurrences.cases["2/-Fo/fn"].median_ms.rg,
  s => s.lookup.cases.nested.median_ms.bawk = 1,
  s => delete s.lookup.cases.key_64_1024.median_ms.after,
  s => delete s.lookup.cases.length_64_use_2,
  s => s.lookup.cases = s.oawk.cases,
  s => s.radix = s.ojq,
  s => delete s.radix.cases.projection.median_ms.bjq,
  s => s.search = s.occurrences,
  s => s.search.cases["17/-Fo/fn"].median_ms.before = 1,
  s => delete s.search.cases["1009/-Foc/Z"].median_ms.bgrep,
  s => s.search.cases["2/-Fo/fn"].median_ms.ogrep = null,
]) {
  const damaged = structuredClone(inputs);
  mutate(damaged);
  assert.throws(() => inputPlots(damaged));
}

const oilImages = new Map();
const archivedFiles = new Map([
  ["./freestanding.json", "bench/agent/commands-current/run-2.json"],
  ["./freestanding-spans-1.json", "bench/agent/commands-current/run-1.json"],
  ["./freestanding-arrays-3.json", "bench/results/freestanding.json"],
]);
for (const suite of suites) {
  const data = read(
    archivedFiles.get(suite.file) ??
    "bench/results/" +
      (suite.file === "./results.json"
        ? "linux-x86_64.json"
        : /^\.\/(freestanding|streams)-/.test(suite.file)
          ? "history/" + suite.file.slice(2)
          : suite.file.slice(2)),
  );
  if (/^(streams|pure)/.test(suite.id)) {
    for (const { tools } of Object.values(data.results)) {
      const key = suite.source + "/" + tools.oil.command[0];
      if (!oilImages.has(key)) oilImages.set(key, tools.oil.executable_sha256);
      assert.equal(tools.oil.executable_sha256, oilImages.get(key), key);
    }
  }
  if (suite.id.startsWith("streams")) {
    assert.equal(data.environment.suite, "streams");
    assert.equal(pipeRounds(data).split("<li>").length - 1, 14);
    assert.deepEqual(data.environment.stdin, latestPipes.environment.stdin);
    for (const [key, row] of Object.entries(latestPipes.results)) {
      const saved = data.results[key];
      assert.equal(saved.sha256, row.sha256);
      for (const [name, tool] of Object.entries(row.tools)) {
        assert.deepEqual(saved.tools[name].command, tool.command);
        if (name !== "oil")
          assert.equal(saved.tools[name].executable_sha256, tool.executable_sha256);
      }
    }
  }
  if (suite.id.startsWith("pure")) {
    assert.equal(data.environment.suite, "freestanding");
    for (const [key, row] of Object.entries(cli.results)) {
      assert.equal(data.results[key].sha256, row.sha256);
      for (const [id, tool] of Object.entries(row.tools)) {
        const candidate = data.results[key].tools[id];
        assert.deepEqual(candidate.command, tool.command);
        if (id !== "oil")
          assert.equal(candidate.executable_sha256, tool.executable_sha256);
      }
    }
  }
  const bars = laboratory(data.results, 0, false);
  assert.equal(
    bars.split('href="#stream"').length - 1,
    (suite.id.startsWith("streams") ? 2 : 3) * Object.keys(data.results).length,
  );
  assert.doesNotMatch(bars, /Infinity|NaN|undefined/);
}
assert.equal(requestedStudy(""), 0);
assert.equal(requestedStudy("?suite=https://invalid.example"), 0);
assert.equal(suites[requestedStudy("?suite=streams")].file, "./streams.json");
const streams = latestPipes;
const streamTools = ["owc", "ohead", "otail", "ocut", "ouniq", "opaste", "otr"];
assert.equal(streams.environment.suite, "streams");
assert.equal(Object.keys(streams.results).length, 14);
const pipeCounts = pipeRounds(streams);
assert.equal(pipeCounts.split("<li>").length - 1, 14);
assert.doesNotMatch(pipeCounts, /[Bb]lood|undefined|NaN/);
const examplePipe = structuredClone(streams);
const pair = examplePipe.results.line_count.tools;
pair.oil.samples = pair.wc.samples.map((s) => [...s]);
pair.oil.samples[1][0] /= 2;
assert.match(pipeRounds(examplePipe), /<span>wc<\/span><b>1\/31<\/b>/);
pair.oil.samples.pop();
assert.throws(() => pipeRounds(examplePipe), /Invalid pipe rounds/);
assert.deepEqual(chartControls(streams.results, "ogrep", "blood"), {
  tools: new Set(streamTools), blood: false, filter: "all", losses: false,
});
assert.equal(chartControls(latestPure.results, "owc", "native").filter, "all");
assert.equal(chartControls(streams.results, "owc", "native").losses, "native");
assert.equal(chartControls(latestPure.results, "ofd", "blood").filter, "ofd");
assert.equal(chartControls(latestPure.results, "ofd", "blood").blood, true);
for (const name of streamTools) {
  const peer = name.slice(1);
  for (const m of metrics.keys()) {
    const markup = laboratory(streams.results, m, true, true, name);
    assert.equal(markup.split('<span>' + name + '</span>').length - 1, 2);
    assert.equal(markup.split('<span>' + peer + '</span>').length - 1, 2);
    assert.equal(markup.split('class="workload"').length - 1, 2);
    assert.equal(markup.split('title="Run ').length - 1, m === 3 ? 0 : 4 * streams.environment.runs);
    assert.doesNotMatch(markup, /[Bb]lood|undefined|NaN/);
    const rows = chartCsv(streams.results, m, name, false, false).trim().split("\r\n");
    assert.equal(rows.length, 5);
    assert.ok(rows[1].includes('"' + name + '","oil"'));
    assert.ok(rows[2].includes('"' + peer + '","native"'));
  }
}
const summary = compatibility({
  "oil-a": { reference: "other", total: 5, passed: 2 },
  "oil-b": { reference: "other", total: 3, passed: 1 },
  "test-a": { reference: "<unsafe>", total: 2, passed: 0 },
});
assert.equal(summary.passed, 3);
assert.equal(summary.total, 10);
assert.match(summary.html, /3<\/strong><small>of 10 matched/);
assert.match(summary.html, /&lt;unsafe&gt;/);
assert.doesNotMatch(summary.html, /<meter|<unsafe>|NaN|Infinity/);
assert.match(
  highlights(controlled, summary, read("bench/results/compiler.json")),
  /1 <small>\/ 11/,
);
assert.match(highlights(controlled, summary, read("bench/results/compiler.json"), matched),
  /5 <small>\/ 5<\/small><\/strong>Oil ahead of both peers/);
assert.match(highlights(controlled, summary, read("bench/results/compiler.json"), tiedPeers),
  /4 <small>\/ 5/);
for (const key of ["compiler", "previous-compiler", "initial-compiler"]) {
  const data = read("bench/results/" + key + ".json");
  const html = compiler(data);
  const slices = html.split('<figure class="trace panel">').slice(1);
  assert.equal(slices.length, 4);
  for (const [i, id] of [
    "fresh_process_check",
    "edit_round_trip",
    "native_flight",
    "wasm_flight",
  ].entries()) {
    const record = data[id];
    assert.equal(slices[i].split("data-ms=").length - 1, record.wall_ms.length);
    assert.ok(
      slices[i].includes('aria-valuemax="' + record.wall_ms.length + '"'),
    );
    assert.match(slices[i], /class="median"/);
  }
}

import { standaloneChecks } from "../site/charts.mjs";
const hostedChecks = read("bench/results/conformance.json");
const x64Study = read("bench/results/standalone-x64.json");
const armStudy = read("bench/results/standalone-arm64.json");
const overall = standaloneChecks(x64Study, hostedChecks);
assert.deepEqual(overall, standaloneChecks(armStudy, hostedChecks));
assert.equal(overall.total, compatibility(hostedChecks).total);
assert.equal(overall.passed, x64Study.summary.total.match);
for (const change of [
  (s) => s.records.pop(),
  (s) => s.records.push(s.records[0]),
  (s) => (s.records[0].result = "skipped"),
  (s) => s.summary.total.match++,
  (s) => (s.groups[s.records[0].group].cases_sha256 = "changed"),
]) {
  const invalid = structuredClone(x64Study);
  change(invalid);
  assert.throws(() => standaloneChecks(invalid, hostedChecks));
}
