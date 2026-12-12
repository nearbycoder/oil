const program = {
  numbered: "ogrep",
  allfiles: "ofd",
  apparent: "odu",
  paths: "ojq",
  tsv: "oawk",
  count: "ogrep",
  dense: "ogrep",
  find: "ofd",
  usage: "odu",
  names: "ojq",
  sum: "oawk",
  line_count: "owc",
  byte_count: "owc",
  first_lines: "ohead",
  first_bytes: "ohead",
  last_lines: "otail",
  last_bytes: "otail",
  cut_field: "ocut",
  cut_bytes: "ocut",
  unique_count: "ouniq",
  duplicates: "ouniq",
  paste_pairs: "opaste",
  paste_serial: "opaste",
  upper: "otr",
  delete_digits: "otr",
};
const pairedLabels = {
  numbered: "Numbered lines",
  allfiles: "List all files",
  apparent: "Apparent bytes",
  paths: "JSON paths",
  tsv: "Sum TSV column",
  count: "Sparse search",
  dense: "Dense search",
  find: "List .rs files",
  usage: "Disk usage",
  names: "JSON names",
  sum: "Sum CSV column",
};
const labels = {
  ...pairedLabels,
  line_count: "Count lines",
  byte_count: "Count bytes",
  first_lines: "First 10,000 lines",
  first_bytes: "First MiB",
  last_lines: "Last 1,000 lines",
  last_bytes: "Last 64 KiB",
  cut_field: "Second field",
  cut_bytes: "First 8 bytes per line",
  unique_count: "Count adjacent runs",
  duplicates: "Repeated lines",
  paste_pairs: "Pair adjacent lines",
  paste_serial: "Join with commas",
  upper: "Uppercase ASCII",
  delete_digits: "Delete digits",
};
export const metrics = [
  "Wall time (ms)",
  "CPU time (ms)",
  "Peak RSS (MiB)",
  "File size (KiB)",
];
const escape = (s) =>
  String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const number = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 5 })
  .format;
export function graph(
  title,
  entries,
  unit,
  { spread = false, note = "", tone = "", uncertain = false, peerNotes, scale } = {},
) {
  if (!entries.some((e) => e.role === "oil" && Number.isFinite(e.value)))
    throw new Error("Missing Oil measurement for " + title);
  const max =
    scale ??
    Math.max(
      ...entries.flatMap((e) => (spread && e.samples ? e.samples : [e.value])),
    );
  const x = (n) => (max ? (100 * n) / max : 0);
  const bars = entries
    .map(({ name, role, value, samples }) => {
      let marks = "",
        detail = "";
      if (spread && samples) {
        const range = [Math.min(...samples), Math.max(...samples)]
          .map(number)
          .join(" – ");
        detail = '<small class="range">' + range + " " + unit + "</small>";
        // Stagger coincident points perpendicular to the measurement axis.
        marks = samples
          .map(
            (n, i) =>
              `<b style="left:${x(n)}%;--lane:${(i % 3) - 1}" title="Run ${i + 1} · ${number(n)} ${unit}"></b>`,
          )
          .join("");
      }
      return (
        '<div class="bar ' +
        role +
        '"><span>' +
        escape(name) +
        '</span><div><i style="width:' +
        x(value) +
        '%"><svg aria-hidden="true" viewBox="0 0 480 16" preserveAspectRatio="none"><use href="#stream"/></svg></i>' +
        marks +
        "</div><span>" +
        number(value) +
        " " +
        unit +
        detail +
        "</span></div>"
      );
    })
    .join("");
  return (
    '<div class="line' +
    (spread ? " spread" : "") +
    '"><strong>' +
    escape(title) +
    gap(entries, uncertain, peerNotes) +
    (note ? (tone ? '<small class="comparison ' + escape(tone) + '">' : "<small>") +
      escape(note) + "</small>" : "") +
    "</strong><div>" +
    bars +
    "</div></div>"
  );
}
const glyphs = {
  ogrep: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6",
  ofd: "M2 6a2 2 0 0 1 2-2h5l3 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6Zm0 4h20",
  odu: "M10 3a9 9 0 1 0 11 11H10V3Zm4 0v7h7a9 9 0 0 0-7-7Z",
  ojq: "M9 3H7a2 2 0 0 0-2 2v5l-3 2 3 2v5a2 2 0 0 0 2 2h2M15 3h2a2 2 0 0 1 2 2v5l3 2-3 2v5a2 2 0 0 1-2 2h-2",
  oawk: "M19 7V4H5l8 8-8 8h14v-3",
  owc: "M4 8h16M4 16h16M10 3l-4 18M18 3l-4 18",
  ohead: "M4 4h16M4 9h16M4 14h11M4 19h6",
  otail: "M4 5h6M4 10h11M4 15h16M4 20h16",
  ocut: "M9 7a3 3 0 1 1-6 0 3 3 0 1 1 6 0Zm0 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM8 9l13 11M8 15 21 4",
  ouniq: "M6 5h14M3 11h10M3 17h7M14 17l2 2 5-6",
  opaste: "M3 4h18v16H3zM12 4v16M6 9h3M15 9h3M6 14h3M15 14h3",
  otr: "M3 8h17l-4-4M21 16H4l4 4",
};
export function gap(entries, uncertain = false, peerNotes) {
  const oil = entries.find((e) => e.role === "oil");
  const rival = entries.find((e) => e.role === "blood") ??
    entries.find((e) => e.role === "native");
  if (!oil || !rival) return "";
  const icon = glyphs[oil.name];
  if (!icon) return "";
  const glyph = '<svg class="workload" aria-hidden="true" viewBox="0 0 24 24"><path d="' + icon + '"/></svg>';
  if (peerNotes) return glyph + peerNotes.map(({ tone, note }) =>
    '<small class="comparison ' + escape(tone) + '">' + escape(note) + "</small>").join("");
  const name = rival.role === "blood" ? "Blood" : escape(rival.name);
  const lead = oil.value < rival.value;
  const ratio = oil.value / rival.value;
  const delta = Math.abs(1 - ratio) * 100;
  const text =
    oil.value === rival.value
      ? "Tied with " + name
      : rival.value === 0
        ? "Above " + name
        : ratio >= 2
          ? number(ratio.toFixed(2)) + "× " + name
          : number(delta >= 0.1 ? delta.toFixed(1) : delta) +
            (lead ? "% below " : "% above ") + name;
  return (
    glyph + '<small class="comparison ' +
    (uncertain ? "uncertain" : lead ? "ahead" : "behind") +
    '">Oil · ' +
    (uncertain ? "gap uncertain" : text) +
    "</small>"
  );
}
// Keep applicable filters when switching runs, including a native loss
// filter. A selection from a different set of programs must never persist.
export function chartControls(results, filter, losses) {
  const tools = new Set(Object.keys(results).map((key) => program[key]));
  const blood = Object.values(results).some((row) =>
    Object.keys(row.tools).some((name) => name.startsWith("b")),
  );
  return {
    tools,
    blood,
    filter: tools.has(filter) ? filter : "all",
    losses: !blood && losses === "blood" ? false : losses,
  };
}

function measurements(results, metric, filter, losses) {
  const divisor = metric >= 2 ? 1024 : 1;
  const unit = ["ms", "ms", "MiB", "KiB"][metric];
  return Object.entries(results)
    .filter(([key]) => filter === "all" || program[key] === filter)
    .map(([key, { tools }]) => {
      if (!tools.oil || !program[key])
        throw new Error("Missing Oil program for " + key);
      const peers = Object.keys(tools).filter((k) => k !== "oil");
      const names = [
        "oil",
        peers.find((t) => t.startsWith("b")),
        peers.find((t) => !t.startsWith("b")),
      ];
      const entries = names.flatMap((t, i) => {
        if (!t) return [];
        const data = tools[t];
        return {
          name: t === "oil" ? program[key] : t === "awk" ? "gawk" : t,
          role: ["oil", "blood", "native"][i],
          command: data.command,
          value:
            (metric === 3 ? data.executable_bytes : data.median[metric]) /
            divisor,
          samples:
            metric === 3 ? null : data.samples.map((s) => s[metric] / divisor),
        };
      });
      return { key, entries, unit };
    })
    .filter(({ entries }) => {
      if (!losses) return true;
      return entries.some((peer) =>
        peer.role === losses && entries[0].value > peer.value
      );
    });
}

export function laboratory(
  results,
  metric,
  spread,
  commands = false,
  filter = "all",
  losses = false,
) {
  return measurements(results, metric, filter, losses)
    .map(({ key, entries, unit }) => {
      let row = graph(labels[key] ?? key, entries, unit, {
        spread: spread && metric !== 3,
      });
      if (commands) {
        const lines = entries.map(({ command }) =>
          command
            .map((part) =>
              /^[a-zA-Z0-9_.,/-]+$/.test(part) ? part : JSON.stringify(part),
            )
            .join(" "),
        );
        row +=
          '<pre class="invocations" aria-label="Lab arguments">' +
          escape(lines.join("\n")) +
          "</pre>";
      }
      return row;
    })
    .join("");
}

export function chartCsv(results, metric, filter, losses, spread) {
  const rows = [
    [
      "workload",
      "query",
      "tool",
      "role",
      "metric",
      "unit",
      "statistic",
      "value",
      "samples",
    ],
  ];
  for (const { key, entries, unit } of measurements(
    results,
    metric,
    filter,
    losses,
  )) {
    for (const entry of entries) {
      const { name, role, samples, value } = entry;
      const prefix = [key, labels[key], name, role, metrics[metric], unit];
      rows.push([
        ...prefix,
        samples ? "median" : "size",
        value,
        samples?.length ?? 1,
      ]);
      if (spread && samples)
        samples.forEach((n, i) =>
          rows.push([...prefix, "run " + (i + 1), n, 1]),
        );
    }
  }
  return (
    rows
      .map((row) =>
        row.map((s) => '"' + String(s).replaceAll('"', '""') + '"').join(","),
      )
      .join("\r\n") + "\r\n"
  );
}

// Chronological measurements. Both graphs in a pair start at zero and
// share a ceiling, so differences in height represent differences in time.
function trace(id, title, record, scale) {
  const { wall_ms: samples, median_ms: median, bytes } = record;
  const y = (ms) => 100 - (scale ? (ms / scale) * 92 : 0);
  const points = samples.map((ms, i) => [
    (400 * i) / Math.max(1, samples.length - 1),
    y(ms),
  ]);
  const d =
    "M" + points.map(([x, y]) => x.toFixed(3) + "," + y.toFixed(3)).join(" L");
  const note = bytes ? " · " + number(bytes) + " B output" : "";
  const start = samples.length - 1;
  const label = (i) => "Run " + (i + 1) + " · " + number(samples[i]) + " ms";
  return `<figure class="trace panel">
    <figcaption><strong>${title}</strong><small>${samples.length} runs${note}</small></figcaption>
    <div class="trace-value">${number(median)} <small>ms</small></div>
    <div class="plot" tabindex="0" role="slider" aria-label="${title} run" aria-valuemin="1"
      aria-valuemax="${samples.length}" aria-valuenow="${samples.length}" aria-valuetext="${label(start)}">
      <svg aria-hidden="true" viewBox="0 0 400 100" preserveAspectRatio="none">
        <defs><linearGradient id="${id}-fade" x1="0" y1="0" x2="0" y2="1">
          <stop stop-color="currentColor" stop-opacity=".46"/>
          <stop offset="1" stop-color="currentColor" stop-opacity=".015"/>
        </linearGradient></defs>
        <path d="${d} V100 H0 Z" fill="url(#${id}-fade)"/>
        <path class="median" d="M0 ${y(median)}h400"/>
        <path class="samples" d="${d}"/>
      </svg>
      ${points.map(([x, y], i) => `<i style="left:${x / 4}%;top:${y}%" data-ms="${number(samples[i])}"></i>`).join("")}
      <span class="probe" aria-hidden="true">${label(start)}</span>
    </div>
    <div class="extent"><span>Min ${number(Math.min(...samples))} ms</span><span>Max ${number(Math.max(...samples))} ms</span></div>
  </figure>`;
}

export function compiler(data) {
  return [
    [
      ["fresh_process_check", "Fresh check"],
      ["edit_round_trip", "One edit"],
    ],
    [
      ["native_flight", "Linux build"],
      ["wasm_flight", "Wasm build"],
    ],
  ]
    .map((pair) => {
      const scale = Math.max(...pair.flatMap(([id]) => data[id].wall_ms));
      return pair
        .map(([id, title]) => trace(id, title, data[id], scale))
        .join("");
    })
    .join("");
}

// Compare samples in their original round, before taking any medians.
export function pipeRounds({ environment, results }) {
  const count = environment.runs;
  if (!Number.isInteger(count) || count < 1) throw Error("Missing pipe rounds");
  return measurements(results, 0, "all", false)
    .map(({ key, entries }) => {
      const [oil, peer] = entries;
      if (entries.length !== 2 || peer.role !== "native" ||
          entries.some((e) => e.samples.length !== count || !e.samples.every(Number.isFinite)))
        throw Error("Invalid pipe rounds for " + key);
      const wins = oil.samples.filter((time, i) => time < peer.samples[i]).length;
      return `<li><strong><code>${oil.name}</code>${labels[key]}</strong>
        <div class="native"><span>${escape(peer.name)}</span><b>${wins}/${count}</b>
          <div class="segments"><i style="--wins:${100 * wins / count}%"></i></div></div></li>`;
    }).join("");
}

// Each segment shows the share of paired wins in an individual run.
export function series(report) {
  const { batches, rounds_per_batch: rounds, comparisons } = report;
  const tasks = new Map();
  const total = rounds * batches;
  if (!Number.isInteger(total) || total < 1) throw Error("Missing rounds");
  for (const row of comparisons) {
    const key = row.task;
    const group = tasks.get(key) ?? {};
    const side = row.rival.startsWith("b") ? "blood" : "native";
    if (group[side] || program[key] !== row.oil || row.batches.length !== batches)
      throw Error("Invalid comparison for " + key);
    let wins = 0;
    const bars = row.batches.map(({ paired }, i) => {
      const n = paired.wins;
      if (!Number.isInteger(n) || n < 0 || n + paired.ties + paired.losses !== rounds || n > rounds)
        throw Error("Invalid paired rounds for " + key);
      wins += n;
      const label = `Run ${i + 1} · ${n}/${rounds}`;
      return `<i style="--wins:${(100 * n) / rounds}%" title="${label}"><span>${label}</span></i>`;
    });
    const peer = row.rival === "awk" ? "gawk" : row.rival;
    group[side] = `<div class="${side}"><span>${escape(peer)}</span><b>${wins}/${total}</b>
      <div class="segments">${bars.join("")}</div></div>`;
    tasks.set(key, group);
  }
  return Object.keys(pairedLabels)
    .map((key) => {
      const group = tasks.get(key);
      if (!group?.blood || !group.native) throw Error("Missing comparison for " + key);
      return `<li><strong><code>${program[key]}</code>${labels[key]}</strong>${group.blood}${group.native}</li>`;
    })
    .join("");
}

export function selfhost(study) {
  const titles = {
    smoke: "Small program",
    levenshtein: "Levenshtein",
    compiler_x64: "Oil for x64",
    compiler_arm64: "Oil for ARM64",
  };
  return study.results.map((row) => buildBars(titles[row.id], row)).join("");
}

function verifyMedian(ns, median, key, runs = 31) {
  if (!Array.isArray(ns) || ns.length !== runs ||
      ns.some((n) => !Number.isSafeInteger(n) || n <= 0) ||
      [...ns].sort((a, b) => a - b)[Math.floor(runs / 2)] / 1e6 !== median)
    throw new Error("Inconsistent compiler samples for " + key);
}

const digest = (s) => typeof s === "string" && /^[a-f0-9]{64}$/.test(s);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const positive = (n) => Number.isSafeInteger(n) && n > 0;

// The 95% sign-test interval spans the 10th–22nd of 31 ordered
// differences or the 23rd–39th of 61. Subtract within rounds first.
function pairedTimes(after, before, summary) {
  if (![31, 61].includes(after.length) || before.length !== after.length)
    throw new Error("Unexpected number of timing pairs");
  const lo = after.length === 31 ? 9 : 22;
  const hi = after.length - 1 - lo;
  const diffs = after.map((n, i) => (n - before[i]) / 1e6).sort((a, b) => a - b);
  if (summary !== null) {
    const close = (a, b) => Number.isFinite(a) && Math.abs(a - b) < 1e-9;
    if (summary?.wins !== diffs.filter(n => n < 0).length ||
        summary.ties !== diffs.filter(n => n === 0).length ||
        summary.losses !== diffs.filter(n => n > 0).length ||
        !close(summary.median_ms, diffs[(lo + hi) / 2]) || summary.interval_95_ms?.length !== 2 ||
        !close(summary.interval_95_ms[0], diffs[lo]) ||
        !close(summary.interval_95_ms[1], diffs[hi]))
      throw new Error("Inconsistent paired measurements");
  }
  return diffs[lo] > 0 ? "behind" : diffs[hi] < 0 ? "ahead" : "uncertain";
}

function timeChange(after, before, summary) {
  if (!summary) throw new Error("Missing paired measurements");
  const tone = pairedTimes(after.samples, before.samples, summary);
  const delta = 100 * (after.value / before.value - 1);
  const sign = delta > 0 ? "+" : "";
  const suffix = tone === "uncertain" ? "% · uncertain" : "% wall time";
  return { tone, note: sign + delta.toFixed(1) + suffix };
}

export const commandSuite = "Freestanding · 5";

// Match the newest report against both its predecessor and the five
// pinned Blood binaries from the earlier full benchmark suite.
function verifyCommandPeers(study, previous, pins) {
  if (study.revisions.before !== "ea3d089a172ac986c498b31bb129bc74c1742d58" ||
      study.revisions.after !== "8d822e80b956ea03289a95ef103cd54b53533f49" ||
      study.compilers.after.compiler_sha256 !== "93494cc0609df9f6c922b8361ce75e151424a137c3dd7016b51c52a11edb59ea" ||
      study.revisions.before !== previous.revisions.after ||
      !same(study.compilers.before, previous.compilers.after) ||
      !same(study.inputs, previous.inputs) || study.environment.core !== 9 ||
      !same(study.environment.child_environment, { LC_ALL: "C", TZ: "UTC" }))
    throw new Error("Mismatched freestanding command run");
  for (const [name, row] of Object.entries(study.results)) {
    const blood = row.tools[row.blood];
    const matches = Object.values(pins.results).map(r => r.tools[row.blood]).filter(Boolean);
    const args = name === "odu" ? ["-j", "1", "-skl", "--exclude", "*.r?", "."] :
      row.tools.after.command.slice(1);
    if (!matches.length || row.blood_skip !== null || !same(blood.command.slice(1), args) ||
        matches.some(tool => tool.executable_sha256 !== blood.executable_sha256 ||
          tool.executable_bytes !== blood.executable_bytes))
      throw new Error("Unverified Blood executable or command for " + name);
    for (const round of study.order) {
      const slots = ["before", "after", row.native, row.blood].map(id =>
        round.indexOf(name + "/" + id));
      if (round.length !== 20 || slots.includes(-1) || Math.abs(slots[0] - slots[1]) !== 1 ||
          new Set(slots.map(i => Math.floor(i / 4))).size !== 1)
        throw new Error("Broken command round for " + name);
    }
  }
}

// Every follow-up starts at the prior run's final revision. Only compare
// times measured in the same run, with one warm pair per round.
export function commandBuilds(study, apps, previous, pins) {
  const tasks = [
    ["ofd", "Match *.rs paths", "fd", null, "tree"],
    ["ogrep", "Count UTF-8 matches", "rg", null, "source"],
    ["oawk", "Sum column three", "awk", "bawk", "table"],
    ["ojq", "Read .ok flags", "jq", null, "events"],
    ["odu", "Exclude *.r? paths", "du", "bdu", "tree"],
  ];
  if (study.schema !== "oil.agent.commands.v1" || study.runs !== (pins ? 61 : 31) || study.warmups !== 2 ||
      study.clock !== "perf_counter_ns" || study.random_seed !== 73547 || study.order.length !== study.runs + 2 ||
      !/^Linux-.*-x86_64-/.test(study.environment.platform) || study.environment.filesystem !== "tmpfs" ||
      !digest(study.compilers.after.compiler_sha256) ||
      Object.keys(study.results).length !== tasks.length)
    throw new Error("Incomplete command study");
  if (pins) verifyCommandPeers(study, previous, pins);
  else {
    const original = previous ?? study;
    for (const side of ["before", "after"]) {
      if (original.revisions[side] !== apps.compilers[side].revision ||
          original.compilers[side].compiler_sha256 !== apps.compilers[side].sha256)
        throw new Error("Command and application revisions differ");
    }
    if (previous && (study.revisions.before !== previous.revisions.after ||
        study.revisions.after !== "ea3d089a172ac986c498b31bb129bc74c1742d58" ||
        !same(study.compilers.before, previous.compilers.after) ||
        !same(study.inputs, previous.inputs) || !same(study.order, previous.order)))
      throw new Error("Mismatched command follow-up");
  }
  const plots = { peers: "", changes: "" };
  if (pins) plots.ahead = 0;
  for (const [name, title, native, earlierBlood, input] of tasks) {
    const blood = pins ? "b" + name.slice(1) : earlierBlood;
    const row = study.results[name];
    const prior = previous?.results[name];
    if (!row || row.native !== native || row.blood !== blood || row.input !== input ||
        !digest(study.inputs[input].sha256) || !digest(row.output_sha256) ||
        (previous && (row.output_sha256 !== prior.output_sha256 ||
          row.output_bytes !== prior.output_bytes)) ||
        Object.keys(row.tools).length !== (blood ? 4 : 3))
      throw new Error("Mismatched command set for " + name);
    function bar(key, role, label) {
      const tool = row.tools[key];
      const oil = role === "oil" || role === "earlier";
      const baseline = prior?.tools[oil ? "after" : key];
      if (!tool || tool.command[0] !== (oil ? name : key) ||
          !digest(tool.executable_sha256) || !positive(tool.executable_bytes) ||
          tool.warmups_ns.length !== 2 || !tool.warmups_ns.every(positive) ||
          (oil && (tool.version !== study.revisions[key] ||
            !same(tool.command, row.tools.before.command))))
        throw new Error("Unexpected command for " + name);
      if (previous && !(pins && role === "blood" && !earlierBlood) && (!same(tool.command, baseline.command) ||
          (key !== "after" && (tool.executable_sha256 !== baseline.executable_sha256 ||
            tool.executable_bytes !== baseline.executable_bytes || tool.version !== baseline.version))))
        throw new Error("Changed reference for " + name + "/" + key);
      verifyMedian(tool.samples_ns, tool.median_ms, name + "/" + key, study.runs);
      return { role, name: label, value: tool.median_ms, samples: tool.samples_ns };
    }
    const oil = bar("after", "oil", name);
    const before = bar("before", "earlier", pins ? "ea3d089" : "before");
    const peers = [oil];
    if (blood) peers.push(bar(blood, "blood", blood));
    peers.push(bar(native, "native", !pins && native === "awk" ? "gawk" : native));
    if (pins) {
      const peerNotes = peers.slice(1).map(peer => {
        const tone = pairedTimes(oil.samples, peer.samples, null);
        const pct = 100 * (oil.value / peer.value - 1);
        const note = pct === 0 ? "Tied with " + peer.name :
          Math.abs(pct).toFixed(1) + (pct < 0 ? "% below " : "% above ") + peer.name;
        return { tone, note: tone === "uncertain" ? note + " · uncertain" : note };
      });
      if (peerNotes.every(p => p.tone === "ahead") && peers.slice(1).every(p => oil.value < p.value))
        plots.ahead++;
      plots.peers += graph(title, peers, "ms", { peerNotes });
    } else {
      const uncertain = !!previous && peers.slice(1).some(peer =>
        pairedTimes(oil.samples, peer.samples, null) === "uncertain");
      plots.peers += graph(title, peers, "ms", { uncertain });
    }
    const change = timeChange(oil, before, row.paired_after_minus_before);
    plots.changes += graph(title, [oil, before], "ms", change);
  }
  return plots;
}

// One fresh process for every check versus a single four-request process.
// Both tools check the entire input on every request, including the repair.
export function checkSessions(study, followup) {
  const cases = [
    ["smoke", "Small program", "smoke.oil", "unknown function"],
    ["packet", "Packet decoder", "tests/portable/packet.oil", "result argument mismatch"],
    ["opaste", "opaste", "tools/opaste/main.oil", ")"],
  ];
  const stages = ["cold", "warm", "invalid", "recovery"];
  const { environment: env, bootstrap_sha256: hashes } = study;
  if (study.revision !== "048f3c538ccd790daed0a18ab886b20e1542025e" ||
      study.ocheck_sha256 !== "49776e27bcf03bc54e35844d321e0ea8170709ce1c9b0149b2c8d717bad2b014" ||
      !digest(hashes["seeds/oil-linux-x64"]) ||
      hashes["seeds/oil-linux-x64"] !== followup.compilers.after.compiler_sha256 ||
      !/^Linux-.*-x86_64-/.test(env.platform) || env.seed !== 73547 ||
      env.runs !== 31 || env.warmups !== 2 || study.order.length !== 33 ||
      Object.keys(study.results).length !== cases.length)
    throw new Error("Mismatched checker study");
  const plots = { total: "", cold: "", warm: "", invalid: "", recovery: "" };
  for (const [key, title, source, diagnostic] of cases) {
    const { phases, four_responses: total } = study.results[key];
    const { cold, warm, invalid, recovery } = phases;
    if (study.results[key].source !== source || Object.keys(phases).length !== stages.length ||
        cold.source_sha256 !== hashes[source] ||
        new Set([cold, warm, invalid].map(p => p.source_sha256)).size !== 3 ||
        recovery.source_sha256 !== warm.source_sha256 || !same(recovery.response, warm.response) ||
        study.order.some(order => {
          const fresh = order.indexOf(key + "/oneshot");
          const checker = order.indexOf(key + "/ocheck");
          return order.length !== 6 || fresh === checker ||
            Math.floor(fresh / 2) !== Math.floor(checker / 2);
        }))
      throw new Error("Mismatched checker inputs for " + key);
    function bar(stage, id, name, role) {
      const all = stage === "total"
        ? Array.from({ length: 33 }, (_, i) =>
            stages.reduce((sum, s) => sum + phases[s][id + "_ns"][i], 0))
        : phases[stage][id + "_ns"];
      if (!Array.isArray(all) || all.length !== 33 || !all.every(positive))
        throw new Error("Invalid checker samples for " + key);
      const samples = all.slice(env.warmups);
      const median = (stage === "total" ? total : phases[stage]).median_ms[id];
      verifyMedian(samples, median, key + "/" + stage);
      return { name, role, value: median * 1000, samples };
    }
    for (const stage of [...stages, "total"]) {
      const phase = stage === "total" ? total : phases[stage];
      if (stage !== "total") {
        const response = phase.response;
        if (!positive(phase.source_bytes) || !digest(phase.source_sha256) ||
            response.schema !== "oil.check.v1" || response.ok !== (stage !== "invalid") ||
            (response.ok ? response.reused !== 0 || response.sourceBytes !== phase.source_bytes ||
              response.diagnostics.length !== 0 : response.diagnostics[0]?.message !== diagnostic))
          throw new Error("Mismatched checker response for " + key + "/" + stage);
      }
      const checker = bar(stage, "ocheck", "ocheck", "oil");
      const fresh = bar(stage, "oneshot", "oil", "earlier");
      plots[stage] += graph(title, [checker, fresh], "µs",
        timeChange(checker, fresh, phase.ocheck_minus_oneshot));
    }
  }
  return plots;
}

// Each 61-pair interval uses the 23rd and 39th ordered percentage changes.
const orderedTimes = times => [...times].sort((a, b) => a - b);
function pairedPercent61(after, before, digits, flag = false) {
  const pct = orderedTimes(after.map((n, i) => 100 * (n - before[i]) / before[i]));
  const tone = pct[22] > 0 ? "behind" : pct[38] < 0 ? "ahead" : "uncertain";
  const suffix = tone === "uncertain" ? " · uncertain" : flag && pct[22] > 5 ? " · flagged" : "";
  return { tone, note: (pct[30] > 0 ? "+" : "") + pct[30].toFixed(digits) + "%" + suffix };
}

// Both compiler-cost reports record raw nanoseconds, without summaries.
function costBar(title, pair, mode) {
  const samples = (side) => {
    const { warmups_ns: warm, samples_ns: times } = pair[side];
    if (!Array.isArray(warm) || warm.length !== 2 || !warm.every(positive) ||
        !Array.isArray(times) || times.length !== 61 || !times.every(positive))
      throw new Error("Invalid build samples for " + title);
    return times;
  };
  const before = samples("before"), after = samples("after");
  return graph(title, [
    { role: "oil", name: mode === "map" ? "oil --map" : "oil", value: orderedTimes(after)[30] / 1e6 },
    { role: "earlier", name: mode === "map" ? "oil" : "prior", value: orderedTimes(before)[30] / 1e6 },
  ], "ms", pairedPercent61(after, before, 2, mode === "default"));
}

function costMatrix(report, jobs, filesystem) {
  const env = report.environment;
  if (!same(report.failures, []) || report.runs !== 61 || report.warmups !== 2 ||
      report.random_seed !== 73547 || report.clock !== "perf_counter_ns" ||
      !/^Linux-.*-x86_64-/.test(env.platform) || env.filesystem !== filesystem ||
      !same(env.affinity, [env.core]) || report.pair_order_first_side.length !== 63 ||
      Object.keys(report.results).length !== jobs.length ||
      jobs.some(job => !same(Object.keys(report.results[job]).sort(), ["after", "before"])))
    throw new Error("Incomplete compiler cost study");
  for (const round of report.pair_order_first_side) {
    const pending = new Set(jobs);
    for (const id of round) {
      const end = id.lastIndexOf("/");
      if (!["before", "after"].includes(id.slice(end + 1)) || !pending.delete(id.slice(0, end)))
        throw new Error("Invalid build pair " + id);
    }
    if (pending.size) throw new Error("Incomplete build round");
  }
}

export function compilerCosts(study, batch, sessions, generated) {
  const tools = ["oil", "ogrep", "ofd", "odu", "ojq", "oawk", "ofmt", "oindex"];
  const shapes = {
    many_functions: "8,193 functions", fanout: "2,048 callees",
    deep_chain: "2,048 calls deep", repeated_files: "33 files",
  };
  const fixtures = Object.keys(shapes).flatMap(k => [k, k + "-forward"]).concat("records");
  const probes = ["oil", "ojq", "many_functions", "fanout", "records"];
  const steps = ["bd2505a", "6ffb722", "5a3682a", "a2fec08", "1e0e261"];
  const modes = ["plain", "mapped"];
  const targets = ["x64", "arm64"];
  const names = [...tools, ...fixtures];
  const image = item => digest(item.sha256) && positive(item.bytes);
  const revisions = Object.keys(study.compilers);
  if (!same(revisions.map(k => k.slice(0, 7)), ["048f3c5", ...steps]) ||
      revisions[0] !== sessions.revision || revisions.at(-1) !== study.source_revision ||
      study.compilers[revisions[0]].sha256 !== sessions.bootstrap_sha256["seeds/oil-linux-x64"] ||
      !Object.values(study.compilers).every(image) ||
      !same(study.outputs["oil/linux-x64"], study.compilers[study.source_revision]) ||
      Object.keys(study.inputs).length !== names.length || Object.keys(study.outputs).length !== 34 ||
      Object.keys(study.maps).length !== probes.length)
    throw new Error("Mismatched compiler cost identities");
  if (batch.source_revision !== study.source_revision ||
      !batch.compilers.before.revision.startsWith("0f1aafc") ||
      !batch.compilers.after.revision.startsWith("2c5b6ac") ||
      !Object.values(batch.compilers).every(image) ||
      ["inputs", "outputs", "maps"].some(k => Object.keys(batch[k]).length !== probes.length) ||
      Object.keys(batch.writes).length !== 10)
    throw new Error("Mismatched batching study");
  costMatrix(study, [
    ...targets.flatMap(cpu => names.map(name => "total/" + name + "/linux-" + cpu)),
    ...[...steps, "map"].flatMap(step => probes.map(name => step + "/" + name)),
  ], "btrfs");
  costMatrix(batch, modes.flatMap(mode => probes.map(name => mode + "/" + name)), "tmpfs");

  function buildTarget(name, cpu) {
    const key = name + "/linux-" + cpu;
    const input = study.inputs[name], output = study.outputs[key];
    const shape = shapes[name.replace(/-forward$/, "")];
    const fixture = generated.results[key];
    if (!image(input) || !input.files.length || !image(output) ||
        (shape && (input.sha256 !== fixture.input_sha256 || output.sha256 !== fixture.output_sha256 ||
          !same(input.files, fixture.args.slice(1, -4)))))
      throw new Error("Mismatched build fixture " + key);
    const title = shape ? shape + (name.endsWith("-forward") ? " · callers first" : " · callees first") : name;
    return costBar(title, study.results["total/" + key], "default");
  }

  // The follow-up repeats the same five x64 inputs, with new compiler seeds.
  for (const name of probes) {
    const input = study.inputs[name], key = name + "/linux-x64";
    const map = study.maps[key], output = study.outputs[key];
    if (!image(map) || !positive(map.functions) || !positive(map.points) ||
        !same(input, batch.inputs[name]) || !same(output, batch.outputs[name]) ||
        !same(map, batch.maps[name]))
      throw new Error("Changed map fixture " + name);
    for (const side of ["before", "after"]) {
      const plain = batch.writes["plain/" + name][side];
      const mapped = batch.writes["mapped/" + name][side];
      const table = side === "before" ? 4 * map.functions : 1;
      if (plain.syscw !== 1 || plain.wchar !== output.bytes ||
          mapped.syscw !== 11 + 3 * input.files.length + table ||
          mapped.wchar !== output.bytes + map.bytes)
        throw new Error("Unexpected map writes for " + name);
    }
  }

  const plots = {};
  for (const cpu of targets) {
    plots["tools-" + cpu] = tools.map(name => buildTarget(name, cpu)).join("");
    plots["generated-" + cpu] = fixtures.map(name => buildTarget(name, cpu)).join("");
  }
  for (const group of [...steps, "map", ...modes]) {
    const report = modes.includes(group) ? batch : study;
    plots[group] = probes.map(name =>
      costBar(shapes[name] ?? name, report.results[group + "/" + name], group)).join("");
  }
  return plots;
}

// The three compilers see the same input in each round. Their percentages
// compare separate medians. The sign tests use paired time differences.
export function readerCosts(study) {
  const { inputs, compilers, results } = study;
  const names = { oil: "Oil compiler", ojq: "ojq", oawk: "oawk", router: "Frame router",
    plain: "Plain integers", named: "Named constants", crowded: "64 live locals",
    forward: "Forward calls", mixed: "Mixed features" };
  const sides = ["before", "reader", "after"];
  if (study.schema !== "oil.const-cost.v1" || study.runs !== 31 || study.warmups !== 2 ||
      study.shuffle !== 73547 || study.environment.filesystem !== "btrfs" ||
      !/^Linux-.*-x86_64-/.test(study.environment.platform) ||
      study.baseline !== "69248b72a146247eec351decb217fc2c362a4916" ||
      study.candidate !== "d8140132142af9d7ca63e51c90e4b83d3ed6fc7a" ||
      !same(Object.keys(inputs), Object.keys(names)) || Object.keys(results).length !== 27 ||
      !same(Object.keys(compilers), sides) || new Set(sides.map(s => compilers[s].sha256)).size !== 3 ||
      new Set(sides.map(s => compilers[s].source_sha256)).size !== 3 ||
      sides.some(s => !digest(compilers[s].source_sha256) || !digest(compilers[s].sha256) ||
        !positive(compilers[s].bytes)) ||
      compilers.before.source_sha256 !== inputs.oil.input_sha256 ||
      compilers.before.sha256 !== inputs.oil["linux-x64"].sha256 ||
      compilers.before.bytes !== inputs.oil["linux-x64"].bytes)
    throw new Error("Mismatched reader experiment");
  const plots = { "linux-x64": "", "linux-arm64": "", check: "" };
  for (const [id, title] of Object.entries(names)) {
    const input = inputs[id], report = input.report;
    if (!positive(input.input_bytes) || !digest(input.input_sha256) || !digest(input.report_sha256) ||
        report.schema !== "oil.check.v1" || !report.ok || report.reused !== 0 ||
        report.diagnostics.length || report.imageBytes !== input["linux-x64"].bytes ||
        report.sourceBytes !== input.input_bytes + input.files.length + input.imports.length - 1)
      throw new Error("Invalid reader input " + id);
    for (const target of Object.keys(plots)) {
      const key = id + "/" + target, row = results[key], image = input[target];
      if (!row || !same(Object.keys(row.samples_ns), sides) || !same(Object.keys(row.median_ms), sides) ||
          (target !== "check" && (!digest(image.sha256) || !digest(image.map_sha256) ||
            !positive(image.bytes) || (id === "named" && image.sha256 !== inputs.plain[target].sha256))))
        throw new Error("Mismatched reader output " + key);
      const { before, reader, after } = row.samples_ns;
      const ms = row.median_ms;
      for (const side of sides) verifyMedian(row.samples_ns[side], ms[side], key + "/" + side);
      const compare = (a, b, summary) => {
        if (!summary) throw new Error("Missing reader comparison " + key);
        return pairedTimes(a, b, summary);
      };
      compare(reader, before, row.reader_minus_before);
      const full = compare(after, before, row.after_minus_before);
      const extra = compare(after, reader, row.after_minus_reader);
      const change = (reference, label, tone) => {
        const pct = 100 * (ms.after / reference - 1);
        return (pct > 0 ? "+" : "") + pct.toFixed(2) + "% vs " + label +
          (tone === "uncertain" ? " (uncertain)" : "");
      };
      plots[target] += graph(title, [
        { role: "oil", name: "oil", value: ms.after },
        { role: "reference", name: "reader", value: ms.reader },
        { role: "earlier", name: "prior", value: ms.before },
      ], "ms", {
        tone: full === extra ? full : "uncertain",
        note: change(ms.before, "prior", full) + " · " + change(ms.reader, "reader", extra),
      });
    }
  }
  return plots;
}

export function bodyReuse(study, builds) {
  const { inputs, binaries, order, samples_ns: samples, fresh_json: responses } = study;
  const { before, after } = inputs.sha256;
  const cases = [
    ["smoke", "Small program", "bootstrap/smoke.oil", 2, "unknown function"],
    ["distance", "Levenshtein", "bench/levenshtein/oil/main.oil", 12, "possible division by zero"],
    ["opaste", "opaste", "bootstrap/tools/opaste/main.oil", 28, "unknown function"],
    ["packet", "Packet decoder", "bootstrap/tests/portable/packet.oil", 4, "result argument mismatch"],
  ];
  const phases = ["cold", "repeat", "edit", "resize", "error", "repair"];
  const tools = ["fresh", "before", "after"];
  if (inputs.revisions.before !== "6768d6b2906e310f4fa6a7988e3f15abaa4368bc" ||
      inputs.revisions.after !== "8892c1904f8ae44b7badb52e7d174c4edc550561" ||
      study.runs !== 61 || study.warmups !== 2 || study.random_seed !== 73547 ||
      study.environment.filesystem !== "tmpfs" || !same(study.environment.affinity, [study.environment.core]) ||
      !/^Linux-.*-x86_64-/.test(study.environment.platform) ||
      order.length !== 63 || order.some(round => round.length !== 12) ||
      [inputs.frames, samples, responses].some(o => Object.keys(o).length !== cases.length) ||
      !same(Object.keys(binaries), ["fresh", "check-before", "check-after"]) ||
      !Object.values(binaries).every(digest) || new Set(Object.values(binaries)).size !== 3 ||
      binaries.fresh !== builds.compilers.before.sha256 ||
      before["bootstrap/seeds/oil-linux-x64"] !== binaries.fresh ||
      before["bootstrap/oil.oil"] !== builds.compilers.before.source_sha256 ||
      Object.keys(before).some(path => !path.startsWith("bootstrap/tools/ocheck/") &&
        before[path] !== after[path]))
    throw new Error("Mismatched body reuse study");
  const plots = { total: "", cold: "", repeat: "", edit: "", resize: "", error: "", repair: "" };
  for (const [id, title, path, count, message] of cases) {
    const frames = inputs.frames[id], rounds = samples[id], replies = responses[id];
    const { cold, repeat, edit, resize, error, repair } = frames;
    const eligible = id !== "packet";
    const skipped = [0, eligible ? count : 0, eligible ? count - 1 : 0, 0, null, 0];
    if (!same(Object.keys(frames), phases) || replies.length !== 6 ||
        cold.sha256 !== before[path] || cold.sha256 !== repeat.sha256 || cold.bytes !== edit.bytes ||
        resize.bytes !== edit.bytes + 1 || !same(resize, repair) ||
        new Set([cold, edit, resize, error].map(f => f.sha256)).size !== 4 ||
        replies[0] !== replies[1] || replies[3] !== replies[5] ||
        !same(Object.keys(rounds), tools) || order.some(round => {
          const positions = tools.map(tool => round.indexOf(id + "/" + tool));
          return positions.includes(-1) || new Set(positions.map(i => Math.floor(i / 3))).size !== 1;
        }))
      throw new Error("Mismatched reuse sequence for " + id);
    for (const [i, phase] of phases.entries()) {
      const frame = frames[phase], reply = JSON.parse(replies[i]);
      if (!digest(frame.sha256) || !positive(frame.bytes) || frame.skipped !== skipped[i] ||
          reply.schema !== "oil.check.v1" || reply.ok !== (phase !== "error") ||
          (reply.ok ? reply.sourceBytes !== frame.bytes || reply.reused !== 0 ||
            reply.count !== count || reply.diagnostics.length !== 0 :
            reply.diagnostics.length !== 1 || reply.diagnostics[0].message !== message))
        throw new Error("Invalid reuse response " + id + "/" + phase);
    }
    for (const tool of tools) {
      if (rounds[tool].length !== 63 || rounds[tool].some(row =>
        !Array.isArray(row) || row.length !== phases.length || !row.every(positive)))
        throw new Error("Invalid reuse samples for " + id);
    }
    for (const phase of Object.keys(plots)) {
      const i = phases.indexOf(phase);
      function bar(key, name, role) {
        // Sum each session before taking medians, keeping all six requests paired.
        const samples = rounds[key].slice(study.warmups).map(row =>
          phase === "total" ? row.reduce((sum, t) => sum + t, 0) : row[i]);
        return { name, role, value: orderedTimes(samples)[30] / 1000, samples };
      }
      const reuse = bar("after", "ocheck", "oil"), prior = bar("before", "prior", "earlier");
      const label = phase === "repeat" || phase === "edit"
        ? title + " · " + frames[phase].skipped + "/" + count + " skipped" : title;
      plots[phase] += graph(label, [reuse, prior, bar("fresh", "oil", "reference")],
        "µs", pairedPercent61(reuse.samples, prior.samples, 1));
    }
  }
  return plots;
}

export function applicationBuilds(study, scaling) {
  const projects = { oil: "Oil compiler", ojq: "ojq", gallery: "Crude gallery" };
  const targets = { "linux-x64": "x64", "linux-arm64": "ARM64" };
  if (study.runs !== 31 || Object.keys(study.results).length !== 6)
    throw new Error("Incomplete application study");
  for (const side of ["before", "after"]) {
    if (!study.compilers[side]?.sha256 ||
        study.compilers[side].sha256 !== scaling.compilers[side]?.sha256)
      throw new Error("Expected the same compiler in both studies");
  }
  return Object.entries(projects).flatMap(([project, title]) =>
    Object.entries(targets).map(([target, cpu]) => {
      const key = project + "/" + target;
      const row = study.results[key];
      if (!row) throw new Error("Missing build " + key);
      const values = { id: key };
      for (const side of ["before", "after"]) {
        const median_ms = row.median_ms[side];
        verifyMedian(row.samples_ns[side], median_ms, key);
        values[side] = { median_ms };
      }
      return buildBars(title + " · " + cpu, values);
    })
  ).join("");
}

function buildBars(title, { id, before, after }, comparison = "speed") {
  const ratio = before.median_ms / after.median_ms;
  if (!title || !Number.isFinite(ratio) || ratio <= 0 || before.median_ms <= 0)
    throw new Error("Invalid compiler measurement for " + id);
  const delta = (after.median_ms / before.median_ms - 1) * 100;
  const ordering = comparison === "order";
  const note = comparison === "speed"
    ? ratio.toFixed(2) + "× build speed"
    : (delta > 0 ? "+" : "") + delta.toFixed(ordering ? 1 : 2) + "% build time";
  return graph(
    title,
    [
      { role: "oil", name: ordering ? "caller" : "after", value: after.median_ms },
      { role: "earlier", name: ordering ? "callee" : "before", value: before.median_ms },
    ],
    "ms",
    { note },
  );
}

function scalingJobs(study, ordering) {
  const programs = new Map([
    ["many_functions", "8,193 functions"],
    ["fanout", "2,048 callees"],
    ["deep_chain", "2,048 calls deep"],
    ["repeated_files", "33 files"],
  ]);
  const targets = new Map([["linux-x64", "x64"], ["linux-arm64", "ARM64"]]);
  const seen = new Set();
  const schema = ordering ? "oil.order.v1" : "oil.language.v1";
  if (ordering && (!study.compilers?.before?.sha256 ||
      study.compilers.before.sha256 !== study.compilers.after?.sha256))
    throw new Error("Declaration order needs the same compiler");
  if (study.schema !== schema || study.runs !== 31 ||
      study.results.length !== programs.size * targets.size)
    throw new Error("Incomplete compiler study");
  return study.results.map((row) => {
    const { id, target, before, after } = row;
    const key = id + "/" + target;
    if (!programs.has(id) || !targets.has(target) || seen.has(key))
      throw new Error("Unexpected compile job " + key);
    seen.add(key);
    for (const side of [before, after]) verifyMedian(side.samples_ns, side.median_ms, key);
    if (ordering && (!row.forward_input_sha256 || row.forward_input_sha256 === row.input_sha256))
      throw new Error("Expected reordered inputs for " + key);
    return { title: programs.get(id) + " · " + targets.get(target), row };
  });
}

export function compilerScaling(study, ordering = false) {
  return scalingJobs(study, ordering)
    .map(({ title, row }) => buildBars(title, row, ordering ? "order" : "speed"))
    .join("");
}

// The earlier order study used the new baseline compiler for both source orders.
export function integratedBuilds(study, order, applications) {
  // The 61-pair study reuses the order fixtures with a newer compiler
  // pair. Match both seed hashes against the independent application run.
  const runs = applications ? 61 : 41;
  const before = applications ? applications.compilers.before.sha256 : order.compilers.after.sha256;
  if (applications && (study.sha256?.after !== applications.compilers.after.sha256 ||
      study.sha256?.after !== applications.results["oil/linux-x64"]?.output_sha256))
    throw new Error("Mismatched integrated compiler and self-build");
  const jobs = scalingJobs(order, true);
  if (study.study !== "compiler" || study.runs !== runs ||
      !/^Linux-.*-x86_64-/.test(study.environment?.platform) ||
      Object.keys(study.results).length !== 2 * jobs.length ||
      study.sha256?.before !== before ||
      !/^[a-f0-9]{64}$/.test(before) ||
      !/^[a-f0-9]{64}$/.test(study.sha256.after) ||
      study.sha256.before === study.sha256.after)
    throw new Error("Invalid integrated compiler study");
  const plots = { callees: "", callers: "" };
  for (const { title, row: reference } of jobs) {
    const { id, target } = reference;
    for (const name of ["callees", "callers"]) {
      const forward = name === "callers";
      const key = id + (forward ? "-forward/" : "/") + target;
      const row = study.results[key];
      const args = forward ? reference.forward_args : reference.args;
      const input = forward ? reference.forward_input_sha256 : reference.input_sha256;
      const baseline = forward ? reference.after : reference.before;
      if (!row || row.input_sha256 !== input || row.output_sha256 !== baseline.output_sha256 ||
          row.stdout !== reference.stdout || JSON.stringify(row.args) !== JSON.stringify(args))
        throw new Error("Mismatched integrated build " + key);
      for (const side of [row.before, row.after])
        verifyMedian(side.samples_ns, side.median_ms, key, study.runs);
      plots[name] += buildBars(title, row, "time");
    }
  }
  return plots;
}

// Both builds use the same native fixtures. Keep an incomplete run visible
// as an error in the site build instead of counting unrun cases as matches.
export function standaloneChecks(study, hosted) {
  const rows = {};
  for (const [name, suite] of Object.entries(hosted)) {
    const group = study.groups[name];
    if (
      !group ||
      group.cases_sha256 !== suite.cases_sha256 ||
      group.selected !== suite.total ||
      group.available !== group.selected
    )
      throw new Error("Mismatched native cases for " + name);
    rows[name] = { reference: suite.reference, passed: 0, total: 0 };
  }
  const seen = new Set();
  for (const { group, name, result } of study.records) {
    const key = group + "/" + name;
    if (!rows[group] || seen.has(key) || !["match", "different"].includes(result))
      throw new Error("Invalid comparison " + key);
    seen.add(key);
    rows[group].total++;
    if (result === "match") rows[group].passed++;
  }
  for (const [name, row] of Object.entries(rows))
    if (row.total !== hosted[name].total)
      throw new Error("Incomplete native cases for " + name);
  const summary = compatibility(rows);
  if (summary.passed !== study.summary.total.match ||
      summary.total !== study.summary.total.selected)
    throw new Error("Inconsistent native match count");
  return summary;
}

// Each segment spans a tool's share of the test set. Its bright part
// indicates passing cases. Leave a narrow gap between adjacent arcs.
export function compatibility(rows) {
  const counts = new Map();
  for (const [name, row] of Object.entries(rows)) {
    const tool = name.split("-")[0];
    const item = counts.get(tool) ?? {
      peer: row.reference,
      total: 0,
      passed: 0,
    };
    item.total += row.total;
    item.passed += row.passed;
    counts.set(tool, item);
  }
  const items = [...counts].sort((a, b) => b[1].total - a[1].total);
  const sum = (key) => items.reduce((n, [, item]) => n + item[key], 0);
  const total = sum("total"),
    passed = sum("passed");
  let offset = 0;
  const arcs = items
    .map(([, item], i) => {
      const length = total
        ? ((100 - items.length * 1.5) * item.total) / total
        : 0;
      const fill = item.total ? (length * item.passed) / item.total : 0;
      const segment = (len, color) =>
        `<circle cx="110" cy="110" r="92" pathLength="100" stroke="${color}" stroke-dasharray="${len} 100" stroke-dashoffset="-${offset}"/>`;
      offset += 0.75;
      const mark = segment(length, "#302e2a") + segment(fill, `var(--arc${i})`);
      offset += length + 0.75;
      return mark;
    })
    .join("");
  const list = items
    .map(
      ([tool, { peer, passed, total }], i) =>
        `<li style="--swatch:var(--arc${i})"><span><strong>${escape(tool)}</strong> vs ${escape(peer)}</span><span>${passed} <em>/ ${total}</em></span></li>`,
    )
    .join("");
  const dial = `<div class="dial"><svg aria-hidden="true" viewBox="0 0 220 220">
    <circle cx="110" cy="110" r="106" pathLength="240" class="ticks" stroke-dasharray="1 2"/>
    ${arcs}
    </svg><div><strong>${passed}</strong><small>of ${total} matched</small></div></div>`;
  return { passed, total, html: dial + "<ul>" + list + "</ul>" };
}

export function highlights(results, checks, timings, commands) {
  const rows = measurements(results, 0, "all", false);
  const wins = rows.filter(({ entries }) =>
    entries.some((e) => e.role === "blood" && entries[0].value < e.value),
  ).length;
  return [
    commands ? ["benchmarks", "dots", commands.ahead, "/ 5", "Oil ahead of both peers"] :
      ["benchmarks", "dots", wins, "/ " + rows.length, "Pure Oil ahead of Blood"],
    [
      "compatibility",
      "verified",
      checks.passed,
      "/ " + checks.total,
      "Pure Oil matches",
    ],
    [
      "compiler",
      "pulse",
      timings.edit_round_trip.median_ms.toFixed(2),
      "ms",
      "Median edit check",
    ],
  ]
    .map(
      ([id, icon, value, unit, label]) =>
        `<a href="#${id}"><svg class="stat-icon" aria-hidden="true"><use href="#${icon}"/></svg><span><strong>${value} <small>${unit}</small></strong>${label}</span><svg class="stat-link" aria-hidden="true"><use href="#arrow"/></svg></a>`,
    )
    .join("");
}
