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
};
const labels = {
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
  { spread = false, note = "", scale } = {},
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
    gap(entries) +
    (note ? "<small>" + escape(note) + "</small>" : "") +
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
};
export function gap(entries) {
  const oil = entries.find((e) => e.role === "oil"),
    blood = entries.find((e) => e.role === "blood");
  if (!oil || !blood) return "";
  const icon = glyphs[oil.name];
  if (!icon) return "";
  const lead = oil.value < blood.value;
  const ratio = oil.value / blood.value;
  const text =
    oil.value === blood.value
      ? "Tied with Blood"
      : blood.value === 0
        ? "Above Blood"
        : ratio >= 2
          ? number(ratio.toFixed(2)) + "× Blood"
          : number(
              Math.abs(1 - ratio) * 100 >= 0.1
                ? (Math.abs(1 - ratio) * 100).toFixed(1)
                : Math.abs(1 - ratio) * 100,
            ) +
            "% " +
            (lead ? "below" : "above") +
            " Blood";
  return (
    '<svg class="workload" aria-hidden="true" viewBox="0 0 24 24"><path d="' +
    icon +
    '"/></svg><small class="comparison ' +
    (lead ? "ahead" : "behind") +
    '">Oil · ' +
    text +
    "</small>"
  );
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
  return Object.keys(labels)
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
  return study.results
    .map(({ id, before, after }) => {
      const ratio = before.median_ms / after.median_ms;
      if (!titles[id] || !Number.isFinite(ratio) || ratio <= 0)
        throw new Error("Invalid compiler measurement for " + id);
      return graph(
        titles[id],
        [
          { role: "oil", name: "after", value: after.median_ms },
          { role: "earlier", name: "before", value: before.median_ms },
        ],
        "ms",
        { note: ratio.toFixed(2) + "× build speed" },
      );
    })
    .join("");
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

export function highlights(results, checks, timings) {
  const rows = measurements(results, 0, "all", false);
  const wins = rows.filter(({ entries }) =>
    entries.some((e) => e.role === "blood" && entries[0].value < e.value),
  ).length;
  return [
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
