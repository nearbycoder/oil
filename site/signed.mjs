import { graph } from "./charts.mjs";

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

function row(title, data) {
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
    { name: "prior", role: "earlier", value: before },
  ], "ms", { tone, note });
}

// Build each view once. The repeat reuses the same full-run rows for
// context but never pools observations from the two experiments.
export function signedPlots(report) {
  const { default: full, steps, signed } = report;
  if (report.runs !== 201 || Object.keys(full).length !== 34 ||
      Object.keys(signed).length !== 4 || Object.keys(steps).length !== 15)
    throw new Error("Incomplete build regression study");
  const panel = rows => '<div class="panel">' + rows.join("") + "</div>";
  const key = name => name + "/linux-x64";
  const plots = {
    focus: panel(focus.flatMap(name => {
      const first = full[key(name)], repeat = steps["repeat/" + key(name)];
      return [row(workload(name) + " · full", first), row(workload(name) + " · repeat", repeat)];
    })),
  };
  const shapes = [...Object.keys(generated).flatMap(k => [k, k + "-forward"]), "records"];
  for (const cpu of ["x64", "arm64"]) {
    for (const [kind, names] of [["tools", tools], ["generated", shapes]])
      plots[kind + "-" + cpu] = panel(names.map(name =>
        row(workload(name), full[name + "/linux-" + cpu])));
  }
  plots.steps = revisions.map(([revision, change], i) => {
    const prior = i ? revisions[i - 1][0] : "1462112e";
    return "<h4>" + change + " · " + prior + " → " + revision + "</h4>" +
      panel(focus.map(name => row(workload(name), steps[revision + "/" + key(name)])));
  }).join("");
  plots.signed = panel(["arithmetic", "guards"].flatMap(name =>
    ["x64", "arm64"].map(cpu => row(name + " · " + cpu, signed[name + "/linux-" + cpu]))));
  return plots;
}
