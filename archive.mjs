import { graph } from "./charts.mjs?v=1402eae56b14";
const units = {
  ms: "ms",
  s: "s",
  x: "×",
  mb: "MB",
  mib: "MiB",
  kib: "KiB",
  "mb/s": "MB/s",
};
const labels = {
  rg: "ripgrep",
  pcre: "PCRE2",
  rivals: "More tools",
  replay: "Agent replay",
  rss: "Peak RSS",
  build: "Build time",
  time: "Wall time",
  cpu: "CPU",
  serial: "Single thread",
  linux: "Linux",
  mac: "macOS",
  jq: "jq",
  ndjson: "Throughput",
  memory: "Peak RSS",
  binary: "Size & memory",
  text: "Text",
  csv: "CSV",
  hard: "Compute",
};
export function archive(rows) {
  const groups = new Map();
  for (const row of rows) {
    const { tool, tab, context } = row;
    if (!groups.has(tool)) groups.set(tool, new Map());
    const family = groups.get(tool);
    if (!family.has(tab))
      family.set(tab, { name: labels[tab], context, charts: [] });
    family.get(tab).charts.push(
      graph(
        row.workload,
        [
          {
            name: tab === "build" ? "blood" : tool,
            role: "blood",
            value: row.blood,
          },
          { name: row.peer, role: "native", value: row.baseline },
        ],
        units[row.unit],
        {
          note:
            row.better === "higher"
              ? "↑ Higher is better"
              : "↓ Lower is better",
        },
      ),
    );
  }
  return groups;
}

import { escapeHTML } from "./view.mjs?v=1402eae56b14";
export function archiveLabels(rows) {
  const counts = new Map();
  for (const { tool } of rows) counts.set(tool, (counts.get(tool) || 0) + 1);
  return Array.from(counts, ([tool, n]) => tool + " · " + n + " rows");
}
export function archiveView(group, index = 0) {
  const tabs = Array.from(group.values());
  const buttons = tabs
    .map(
      ({ name, charts }, i) =>
        '<button aria-pressed="' +
        (i === index) +
        '">' +
        escapeHTML(name) +
        " · " +
        charts.length +
        "</button>",
    )
    .join("");
  const { context, charts } = tabs[index];
  return {
    buttons,
    html: '<p class="fine">' + escapeHTML(context) + "</p>" + charts.join(""),
  };
}
