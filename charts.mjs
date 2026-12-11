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
        marks = samples
          .map(
            (n) =>
              '<b style="left:' +
              x(n) +
              '%" title="' +
              number(n) +
              " " +
              unit +
              '"></b>',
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
        '%"></i>' +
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
      const blood = entries.find((e) => e.role === "blood");
      return blood && entries[0].value > blood.value;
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
        .map(([id, title]) => {
          const { median_ms: value, wall_ms: samples, bytes } = data[id];
          const note =
            samples.length +
            " runs" +
            (bytes ? " · " + number(bytes) + " B output" : "");
          return graph(
            title,
            [{ role: "oil", name: "oil", value, samples }],
            "ms",
            { spread: true, note, scale },
          );
        })
        .join("");
    })
    .join("");
}
