import { graph } from "./charts.mjs?v=18a3d9bf9269";

const ordering = {
  "Ordering · 11 files": {
    ids: "Eight-digit IDs",
    wide: "Signed integers up to 21 digits",
    prices: "Prices in hundredths",
    exponents: "Scientific notation",
    scores: "Unique scores from 0 to 49",
    paths: "API paths",
    hashes: "Hex strings",
    entries: "Events by timestamp",
    stable: "Reversed events with ties",
    large: "One array of 20,000 IDs",
    precision: "Unique values among close decimals",
  },
  "Controls": {
    equality: "Structural equality",
    projection: "Packed projection",
  },
};
const grouping = {
  "Grouped totals": {
    unfiltered: "Unfiltered totals",
    grouped: "Record filter",
    field: "Field filter",
    many_keys: "1,024 keys",
    delimited: "Comma-delimited totals and counts",
    nested: "Nested arrays",
    wide: "Last of 128 fields",
  },
  "Other interpreter programs": {
    records: "Error records",
    long: "Long error records",
    all_match: "Every record matches",
    mixed_branches: "Mixed branches",
  },
  "Control": { packed: "Packed sum" },
};

function plot(report, groups, runs, oil, blood, native) {
  const { cases } = report;
  const keys = Object.values(groups).flatMap(group => Object.keys(group));
  if (report.runs !== runs || Object.keys(cases).length !== keys.length ||
      keys.some(key => !cases[key]))
    throw new Error("Incomplete input study for " + oil);

  function row(key, title) {
    const { median_ms: ms, interval_95_ms: interval } = cases[key];
    const excluded = oil === "oawk" && key === "nested";
    const bars = [
      { name: oil, role: "oil", value: ms.after },
      { name: "baseline", role: "earlier", value: ms.before },
    ];
    if (!excluded) bars.push({ name: blood, role: "blood", value: ms[blood] });
    bars.push({ name: native, role: "native", value: ms[native] });
    if (Object.keys(ms).length !== bars.length ||
        !bars.every(bar => Number.isFinite(bar.value) && bar.value > 0) ||
        !Array.isArray(interval) || interval.length !== 2 ||
        !interval.every(Number.isFinite) || interval[0] > interval[1])
      throw new Error("Invalid input measurements for " + oil + "/" + key);

    // Only the two Oil builds are adjacent in each round. Replace graph's
    // automatic peer annotation with the paired Oil comparison.
    const tone = interval[0] > 0 ? "behind" : interval[1] < 0 ? "ahead" : "uncertain";
    const change = 100 * (ms.after / ms.before - 1);
    const note = (change > 0 ? "+" : "") + change.toFixed(1) + "% vs baseline" +
      (tone === "uncertain" ? " · uncertain" : "");
    const peerNotes = [{ tone, note }];
    if (excluded) peerNotes.push({ tone: "unavailable", note: "bawk rejected the syntax · no timing" });
    return graph(title, bars, "ms", { peerNotes });
  }

  return Object.entries(groups).map(([heading, tasks]) =>
    "<h4>" + heading + '</h4><div class="panel">' +
    Object.entries(tasks).map(([key, title]) => row(key, title)).join("") + "</div>"
  ).join("");
}

export function inputPlots({ ojq, oawk }) {
  return {
    ojq: plot(ojq, ordering, 31, "ojq", "bjq", "jq"),
    oawk: plot(oawk, grouping, 51, "oawk", "bawk", "gawk"),
  };
}
