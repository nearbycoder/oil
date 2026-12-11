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
const number = (n) =>
  n.toLocaleString("en-US", { maximumSignificantDigits: 5 });
export function graph(
  title,
  entries,
  unit,
  { spread = false, note = "", scale } = {},
) {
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
    (note ? "<small>" + escape(note) + "</small>" : "") +
    "</strong><div>" +
    bars +
    "</div></div>"
  );
}
export function laboratory(results, metric, spread) {
  const divisor = metric >= 2 ? 1024 : 1;
  const unit = ["ms", "ms", "MiB", "KiB"][metric];
  return Object.entries(results)
    .map(([key, { tools }]) => {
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
          value:
            (metric === 3 ? data.executable_bytes : data.median[metric]) /
            divisor,
          samples:
            metric === 3 ? null : data.samples.map((s) => s[metric] / divisor),
        };
      });
      return graph(labels[key] ?? key, entries, unit, {
        spread: spread && metric !== 3,
      });
    })
    .join("");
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
