import { graph } from "./charts.mjs?v=335f9f8e4d22";

const recordCompiler = "b1a4951444b296f18ebd6a9e76b06e5aaf37b568";
const tools = ["oil", "ogrep", "ofd", "odu", "ojq", "oawk", "ofmt", "oindex"];
const generated = {
  many_functions: "8,193 functions",
  fanout: "2,048 callees",
  deep_chain: "2,048 calls deep",
  repeated_files: "33 files",
};
const focus = ["deep_chain-forward", "deep_chain", "fanout-forward"];
const revisions = [
  ["ae9e60ee", "Reachability"],
  ["8d822e80", "Signed integers"],
  ["7347f6fd", "Result obligations and cycle diagnostics"],
  ["15cafea7", "Final compiler"],
];

function workload(key) {
  const [name, order] = key.split("-");
  return generated[name]
    ? generated[name] + (order ? " · callers first" : " · callees first")
    : name;
}

function row(title, data, prior = "prior") {
  const { before_ms: before, after_ms: after, paired_median_pct: pct,
    interval_95_pct: interval, losses } = data;
  if (![before, after].every(n => Number.isFinite(n) && n > 0) ||
      !Array.isArray(interval) || interval.length !== 2 || ![pct, ...interval].every(Number.isFinite) ||
      interval[0] > pct || pct > interval[1] ||
      !Number.isInteger(losses) || losses < 0 || losses > 201)
    throw new Error("Invalid paired results for " + title);
  const [lo, hi] = interval;
  const tone = lo > 0 ? "behind" : hi < 0 ? "ahead" : "uncertain";
  const mark = lo > 5 ? " · flagged" : tone === "uncertain" ? " · uncertain" : "";
  const note = (pct > 0 ? "+" : "") + pct.toFixed(2) + "% [" + lo.toFixed(2) + ", " +
    hi.toFixed(2) + "]" + mark + " · " + losses + (losses === 1 ? " loss" : " losses");
  return graph(title, [
    { name: "oil", role: "oil", value: after },
    { name: prior, role: "earlier", value: before },
  ], "ms", { tone, note });
}

const panel = rows => '<div class="panel">' + rows.join("") + "</div>";
function buildPlots(results, baseline) {
  const views = {};
  const prefix = baseline ? baseline + "/" : "";
  const shapes = [...Object.keys(generated).flatMap(k => [k, k + "-forward"]), "records"];
  for (const cpu of ["x64", "arm64"]) {
    for (const [kind, names] of [["tools", tools], ["generated", shapes]])
      views[kind + "-" + cpu] = panel(names.map(name =>
        row(workload(name), results[prefix + name + "/linux-" + cpu], baseline)));
  }
  return views;
}

// Build each view once. The repeat reuses the same full-run rows for
// context but never pools observations from the two experiments.
export function signedPlots(report) {
  const { default: full, steps, signed } = report;
  if (report.runs !== 201 || Object.keys(full).length !== 34 ||
      Object.keys(signed).length !== 4 || Object.keys(steps).length !== 15)
    throw new Error("Incomplete build regression study");
  const key = name => name + "/linux-x64";
  const plots = {
    ...buildPlots(full),
    focus: panel(focus.flatMap(name => {
      const first = full[key(name)], repeat = steps["repeat/" + key(name)];
      return [row(workload(name) + " · full", first), row(workload(name) + " · repeat", repeat)];
    })),
  };
  plots.steps = revisions.map(([revision, change], i) => {
    const prior = i ? revisions[i - 1][0] : "1462112e";
    return "<h4>" + change + " · " + prior + " → " + revision + "</h4>" +
      panel(focus.map(name => row(workload(name), steps[revision + "/" + key(name)])));
  }).join("");
  plots.signed = panel(["arithmetic", "guards"].flatMap(name =>
    ["x64", "arm64"].map(cpu => row(name + " · " + cpu, signed[name + "/linux-" + cpu]))));
  const studies = { earlier: plots };
  compareBuilds(studies, report.recovery, "", "1e15b7d97d62c6eced45703ae68a90f9b86b57bf");
  compareBuilds(studies, report.records, "records-", recordCompiler);
  compareBuilds(studies, report.first, "first-", recordCompiler, 61);
  return studies;
}

function compareBuilds(studies, { candidate, pairs, results, runs }, prefix, expected, count = 201) {
  const baselines = ["15cafea740fef3fc42b397a493d69f8c0f9204c0", "1462112ec78cf6fb10185046fe16157f439fb0ae"];
  if (candidate !== expected || runs !== count || Object.values(results).some(r => r.losses > runs) ||
      Object.keys(results).length !== 68 || Object.keys(pairs).length !== 2)
    throw new Error("Incomplete compiler recovery study");
  for (const base of baselines) {
    const label = base.slice(0, 8);
    if (pairs[label]?.length !== 2 || pairs[label][0] !== base || pairs[label][1] !== candidate)
      throw new Error("Mismatched compiler pair " + label);
    studies[prefix + label] = buildPlots(results, label);
  }
}
