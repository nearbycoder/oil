import { graph } from "./charts.mjs?v=8a8e14486321";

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

const occurrenceCases = {
  "Print or count individual matches": {
    "1009/-Fo/fn": "-Fo 'fn ' · stride 1,009",
    "17/-Fo/fn": "-Fo 'fn ' · stride 17",
    "2/-Fo/fn": "-Fo 'fn ' · stride 2",
    "1009/--count-matches/fn": "-F --count-matches 'fn ' · stride 1,009",
    "17/--count-matches/fn": "-F --count-matches 'fn ' · stride 17",
    "2/--count-matches/fn": "-F --count-matches 'fn ' · stride 2",
  },
  "Controls": {
    "1009/-Fc/fn": "-Fc 'fn ' · stride 1,009",
    "1009/-Fvc/fn": "-Fvc 'fn ' · stride 1,009",
    "1009/-Fc/xy": "-Fc xy · stride 1,009",
    "1009/-Fc/offset_Z": "-Fc offset_Z · stride 1,009",
    "1009/-Fn/offset_Z": "-Fn offset_Z · stride 1,009",
    "1009/--count-matches/offset_Z": "-F --count-matches offset_Z · stride 1,009",
    "1009/--count-matches/xy": "-F --count-matches xy · stride 1,009",
    "1009/-Foc/Z": "-Foc Z · stride 1,009",
    "1009/-Fn/fn": "-Fn 'fn ' · stride 1,009",
    "1009/--count-matches/Xet": "-F --count-matches Xet · stride 1,009",
    "17/-Fc/fn": "-Fc 'fn ' · stride 17",
    "17/-Fvc/fn": "-Fvc 'fn ' · stride 17",
    "2/-Fc/fn": "-Fc 'fn ' · stride 2",
    "2/-Fvc/fn": "-Fvc 'fn ' · stride 2",
    "utf8/-Fc/needle": "-Eutf-8 -Fc needle · UTF-8",
  },
};
const lookupCases = {
  // The first twelve fixtures repeat the grouping study with fresh timings.
  ...grouping,
  "Counting and summing · 8,000 records": {
    count_records: "Read the record count",
    counter: "Increment one counter",
    counter_map: "Increment a counter per group",
    sum_map: "Add a field per group",
  },
  "Key width and group count": {
    key_4_16: "4-byte keys · 16 groups",
    key_4_1024: "4-byte keys · 1,024 groups",
    key_16_16: "16-byte keys · 16 groups",
    key_16_1024: "16-byte keys · 1,024 groups",
    key_64_16: "64-byte keys · 16 groups",
    key_64_1024: "64-byte keys · 1,024 groups",
  },
  "Numeric values · 256 groups": {
    value_unsigned: "Unsigned integers",
    value_signed: "Negative integers",
    value_decimal: "Negative fixed-point values",
  },
  "Same input, different key field · 1,024 groups": {
    length_4_use_1: "4-byte first field · use field 1",
    length_4_use_2: "4-byte first field · use field 2",
    length_16_use_1: "16-byte first field · use field 1",
    length_16_use_2: "16-byte first field · use field 2",
    length_64_use_1: "64-byte first field · use field 1",
    length_64_use_2: "64-byte first field · use field 2",
  },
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
    if (blood && !excluded) bars.push({ name: blood, role: "blood", value: ms[blood] });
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

export function inputPlots({ ojq, oawk, occurrences, lookup }) {
  return {
    ojq: plot(ojq, ordering, 31, "ojq", "bjq", "jq"),
    oawk: plot(oawk, grouping, 51, "oawk", "bawk", "gawk"),
    occurrences: plot(occurrences, occurrenceCases, 51, "ogrep", null, "rg"),
    lookup: plot(lookup, lookupCases, 51, "oawk", "bawk", "gawk"),
  };
}
