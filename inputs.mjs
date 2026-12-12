import { graph } from "./charts.mjs?v=f03ddf779dbc";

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

// The studies share labels for repeated inputs. Each plot always gets
// all its measurements from one report, including its baseline and peers.
function labels(source, keys) {
  return Object.fromEntries(keys.map(key => [key, source[key]]));
}
const files = ordering["Ordering · 11 files"];
const startCases = {
  "Filter and total by group": {
    mixed_totals: "ERROR at the start or timeout anywhere",
    branches_totals: "ERROR, WARN or timeout anywhere",
    shared_totals: "Four branches with a shared prefix",
    nullable_totals: "Three branches with an optional byte",
    group_totals: "Two anchored alternatives or timeout",
  },
  "Regex matching and totals": {
    branches: "Three unanchored alternatives",
    shared: "Four branches with a shared prefix",
    tail: "Match the end or a timeout status",
    prefix: "Status followed by retry or timeout",
    empty: "Allow an empty match at the end",
    class: "Character class in one branch",
    allanchors: "Two anchored alternatives",
    case: "Ignore letter case",
    disagree: "Shared first byte, different second byte",
    any_suffix: "One alternative is a single byte",
    rare: "Rare matches",
    word: "Require a word boundary",
    dense: "32 near misses per line",
    dynamic: "Change the pattern on each record",
  },
  ...lookupCases,
};
const repeatCases = {
  "Filter and total by group": labels(startCases["Filter and total by group"], [
    "mixed_totals", "branches_totals", "shared_totals",
  ]),
  "Grouped totals": grouping["Grouped totals"],
  "Other interpreter programs": {
    ...labels(grouping["Other interpreter programs"], ["records", "long"]),
    branches: "Single total for ERROR, WARN or timeout",
    value_decimal: "Negative fixed-point values · 256 groups",
    length_64_use_1: "64-byte first field · use field 1 · 1,024 groups",
  },
  "Control": grouping.Control,
};
const filterCases = {
  "Log filters": labels(startCases["Filter and total by group"], [
    "group_totals", "nullable_totals", "branches_totals",
  ]),
  "Matching and totals": labels(startCases["Regex matching and totals"], [
    "class", "case", "empty", "dense", "dynamic",
  ]),
  "Controls": {
    ...labels(grouping["Grouped totals"], ["grouped", "unfiltered"]),
    value_decimal: repeatCases["Other interpreter programs"].value_decimal,
    ...grouping.Control,
  },
};
const compareCases = {
  "Single-value comparisons": {
    equality: "Compare 20,000 pairs for equality",
    fields: "Test whether actual meets goal",
    threshold: "Compare a field with 100",
    diff: "Map field differences",
    match: "Count matching fields",
    nested: "Compare a nested metric with its target",
    joined: "Compare array elements in reverse order",
    iterator: "Regions exceeding their goal",
    self: "Compare each input with itself",
  },
  "Controls": {
    control: "Add two fields",
    multikey: "Compare against two values",
    identity: "Return each input",
    literal: "Return true for each input",
    length: "Measure the input length",
    first: "Return the first element",
    projection: ordering.Controls.projection,
  },
  "Ordering · 11 files": files,
};
const scanCases = {
  "Scanner inputs": {
    decimalpairs: "Compare decimals with signed exponents",
    textpairs: "Compare ASCII service names",
    escpairs: "Compare Unicode and escaped strings",
    boolpairs: "Compare booleans and nulls",
    longpairs: "Compare strings sharing a 1,024-byte prefix",
    numbers: "Test 128 integers per array against 40",
    csv: "Write 5,000 nested job records as CSV",
    whitespace: "Compare 123.00 and 123 with tabs and CRLF",
  },
  ...compareCases,
};
const radixCases = {
  "Compact scalar arrays": labels(files, ["ids", "scores", "wide", "prices", "paths", "hashes"]),
  "Other ordering files": labels(files, ["large", "exponents", "precision", "entries", "stable"]),
  "Controls": ordering.Controls,
};
const searchCases = {
  "Six searches with matches": occurrenceCases["Print or count individual matches"],
  "Four searches without matches": labels(occurrenceCases.Controls, [
    "1009/--count-matches/offset_Z", "1009/--count-matches/xy", "1009/-Foc/Z", "1009/--count-matches/Xet",
  ]),
};

function percent(value, reference) {
  const change = 100 * (value / reference - 1);
  // Scientific notation in the radix study changes by less than 0.005%.
  const digits = Math.abs(change) < 0.005 ? 3 : Math.abs(change) < 0.05 ? 2 : 1;
  return (change > 0 ? "+" : "") + change.toFixed(digits) + "%";
}

function panels(report, groups, runs, study, row) {
  const { cases } = report;
  const keys = Object.values(groups).flatMap(group => Object.keys(group));
  if (report.study !== study || report.runs !== runs || Object.keys(cases).length !== keys.length ||
      keys.some(key => !cases[key]))
    throw new Error("Incomplete input study for " + study);

  return Object.entries(groups).map(([heading, tasks]) =>
    "<h4>" + heading + '</h4><div class="panel">' +
    Object.entries(tasks).map(([key, title]) => row(cases[key], key, title)).join("") + "</div>"
  ).join("");
}

// The three-way search measured one Oil executable. Differences are
// ratios of medians within that run, with no prior Oil bar.
function searchPlot(report) {
  return panels(report, searchCases, 51, "ogrep-blood", ({ median_ms: ms }, key, title) => {
    const bars = [
      { name: "ogrep", role: "oil", value: ms.ogrep },
      { name: "bgrep", role: "blood", value: ms.bgrep },
      { name: "rg", role: "native", value: ms.rg },
    ];
    if (Object.keys(ms).length !== bars.length ||
        !bars.every(bar => Number.isFinite(bar.value) && bar.value > 0))
      throw new Error("Invalid search measurements for " + key);
    const note = percent(ms.ogrep, ms.bgrep) + " vs bgrep · " + percent(ms.ogrep, ms.rg) + " vs rg";
    return graph(title, bars, "ms", { peerNotes: [{ tone: "measured", note }] });
  });
}

function plot(report, groups, runs, study, blood, native) {
  const oil = study.split("-")[0];
  return panels(report, groups, runs, study, (data, key, title) => {
    const { median_ms: ms, interval_95_ms: interval } = data;
    const excluded = oil === "oawk" && ["nested", "case", "word"].includes(key);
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
    const note = percent(ms.after, ms.before) + " vs baseline" +
      (tone === "uncertain" ? " · uncertain" : "");
    const peerNotes = [{ tone, note }];
    if (excluded) peerNotes.push({ tone: "unavailable", note: key === "nested"
      ? "bawk rejected the syntax · no timing" : "bawk output differed · no timing" });
    return graph(title, bars, "ms", { peerNotes });
  });
}

export function inputPlots({ radix, search, ojq, oawk, occurrences, lookup, starts, compare, literals, repeat, scan, grouped }) {
  return {
    grouped: plot(grouped, filterCases, 51, "oawk-groups-next", "bawk", "gawk"),
    radix: plot(radix, radixCases, 51, "ojq-radix", "bjq", "jq"),
    search: searchPlot(search),
    ojq: plot(ojq, ordering, 31, "ojq-order2", "bjq", "jq"),
    oawk: plot(oawk, grouping, 51, "oawk-groups", "bawk", "gawk"),
    occurrences: plot(occurrences, occurrenceCases, 51, "ogrep-occurrences", null, "rg"),
    lookup: plot(lookup, lookupCases, 51, "oawk-lookup", "bawk", "gawk"),
    starts: plot(starts, startCases, 51, "oawk-starts", "bawk", "gawk"),
    compare: plot(compare, compareCases, 31, "ojq-compare", "bjq", "jq"),
    literals: plot(literals, startCases, 51, "oawk-literals", "bawk", "gawk"),
    repeat: plot(repeat, repeatCases, 51, "oawk-literals/repeat", "bawk", "gawk"),
    scan: plot(scan, scanCases, 31, "ojq-scan", "bjq", "jq"),
  };
}
