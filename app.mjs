import { picker } from "./picker.mjs?v=ff195601d4a9";
import { samples } from "./samples.mjs?v=ff195601d4a9";
const $ = (id) => document.getElementById(id);
const editor = $("source");
const example = picker(
  $("example"),
  samples.map(([label]) => label),
  load,
);
const escapeHTML = (s) =>
  s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
function color() {
  const text = editor.value;
  document.querySelector(".gutter").textContent = text
    .split("\n")
    .map((_, i) => i + 1)
    .join("\n");
  const re = /\/\/[^\n]*|"(?:\\.|[^"\\])*"|[a-zA-Z_]\w*|\d+/g;
  let html = "",
    start = 0;
  for (const m of text.matchAll(re)) {
    html += escapeHTML(text.slice(start, m.index));
    const word = m[0];
    start = m.index + word.length;
    const cls = word.startsWith("//")
      ? "comment"
      : word.startsWith('"')
        ? "str"
        : /^(record|try|match|fn|if|else|let|in|with|fold|for|export|needs)$/.test(
              word,
            )
          ? "kw"
          : /^(result|u64|bytes|bool|unit)$/.test(word)
            ? "ty"
            : /^\d|^(true|false)$/.test(word)
              ? "num"
              : text[start] === "("
                ? "fn"
                : "";
    html += '<span class="' + cls + '">' + escapeHTML(word) + "</span>";
  }
  $("color").innerHTML = html + escapeHTML(text.slice(start)) + "\n";
  scrollCode();
}
function scrollCode() {
  $("color").scrollTop = editor.scrollTop;
  $("color").scrollLeft = editor.scrollLeft;
  document.querySelector(".gutter").scrollTop = editor.scrollTop;
}
let worker,
  timer,
  latest,
  json = false;
function show() {
  $("agent").setAttribute("aria-pressed", json);
  $("output").setAttribute("aria-pressed", !json);
  const err = latest?.diagnostics?.[0];
  $("value").classList.toggle("simple", !json && latest?.ok === true);
  $("value").parentElement.classList.toggle("error", latest?.ok === false);
  $("value").textContent = !latest
    ? "Run to see the result."
    : json
      ? JSON.stringify(latest, null, 2)
      : err
        ? [
            err.code + " · " + err.message,
            err.line ? "Line " + err.line + ", column " + err.column : "",
            err.help,
          ]
            .filter(Boolean)
            .join("\n\n")
        : latest.output;
  $("status").textContent = !latest
    ? ""
    : latest.ok
      ? "✓ Checked  ·  " +
        latest.reused +
        " / " +
        latest.definitions.length +
        " definitions reused"
      : "Execution stopped";
}
function resetWorker() {
  clearTimeout(timer);
  worker?.terminate();
  worker = null;
}
function run(action = "eval") {
  clearTimeout(timer);
  if (timer) resetWorker();
  if (!worker) worker = new Worker("./worker.mjs?v=ff195601d4a9", { type: "module" });
  $("status").textContent = "Checking…";
  const fail = (message) => {
    resetWorker();
    timer = null;
    latest = { ok: false, diagnostics: [{ code: "Web", message }] };
    show();
  };
  timer = setTimeout(
    () => fail("Time limit reached. Try a smaller program."),
    4000,
  );
  worker.onerror = () =>
    fail("Unable to load Oil. Reload the page and try again.");
  worker.onmessage = ({ data }) => {
    clearTimeout(timer);
    timer = null;
    if (data.failure) return fail(data.failure);
    if (action === "format" && data.ok) {
      editor.value = data.output;
      color();
      run();
      return;
    }
    latest = data;
    show();
  };
  worker.postMessage({ source: editor.value, action });
}
function load() {
  const [, hint, source] = samples[example()];
  $("hint").textContent = hint;
  editor.value = source;
  editor.scrollLeft = editor.scrollTop = 0;
  latest = null;
  json = false;
  show();
  color();
  run();
}

$("run").onclick = () => run();
$("format").onclick = () => run("format");
$("reset").onclick = load;
$("agent").onclick = () => {
  json = true;
  show();
};
$("output").onclick = () => {
  json = false;
  show();
};
editor.onscroll = scrollCode;
editor.oninput = () => {
  if (timer) {
    resetWorker();
    timer = null;
  }
  latest = null;
  color();
  show();
};
editor.onkeydown = (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    run();
  }
  if (e.key === "Tab" && !e.shiftKey) {
    e.preventDefault();
    editor.setRangeText(
      "    ",
      editor.selectionStart,
      editor.selectionEnd,
      "end",
    );
    editor.oninput();
  }
};
if (!navigator.platform.includes("Mac"))
  document.querySelector("kbd").textContent = "Ctrl ↵";
for (const [button, id] of [
  ["copy-result", "value"],
  ["copy-commands", "commands"],
]) {
  const b = $(button),
    icon = b.innerHTML;
  b.onclick = async () => {
    try {
      await navigator.clipboard.writeText($(id).textContent);
      b.textContent = "Copied";
    } catch {
      b.textContent = "Copy failed";
    }
    setTimeout(() => (b.innerHTML = icon), 1400);
  };
}
load();
import { metrics, laboratory } from "./charts.mjs?v=ff195601d4a9";

async function benchmarks() {
  const files = [
    "./results.json?v=ff195601d4a9",
    "./previous-tools.json?v=ff195601d4a9",
    "./initial-tools.json?v=ff195601d4a9",
  ];
  const studies = await Promise.all(files.map(loadData));
  let { results, environment } = studies[0];
  switchRun(["current", "previous", "baseline"], (index) => {
    ({ results, environment } = studies[index]);
    $("raw").href = files[index];
    $("scope").textContent = [
      "Five Oil commands, Blood and the native tools ran on identical inputs. Each output was checked before timing.",
      "The same eleven tasks before the numbered search optimization. Each suite is a separate run on the same machine.",
      "The first Oil programs used fixed queries. Each ran on the same input as Blood and the native tools.",
    ][index];
    chart();
  });
  let spread = false,
    commands = false;
  function chart() {
    $("chart").innerHTML = laboratory(results, metric(), spread, commands);
    $("spread").hidden = metric() === 3;
    $("measure").textContent =
      metric() === 3
        ? "Executable sizes exclude shared libraries. Repeated tasks can use the same binary."
        : "Median of " +
          environment.runs +
          " runs on one Linux CPU. " +
          (spread
            ? "Dots mark individual measurements. Each range shows the minimum and maximum. "
            : "") +
          "JSON projection uses yyjson.";
  }
  const metric = picker($("metric"), metrics, chart);
  $("arguments").onclick = () => {
    commands = !commands;
    $("arguments").setAttribute("aria-pressed", commands);
    $("arguments-note").hidden = !commands;
    chart();
  };
  $("spread").onclick = () => {
    spread = !spread;
    $("spread").setAttribute("aria-pressed", spread);
    chart();
  };
  chart();
}
benchmarks().catch(
  () =>
    ($("measure").textContent =
      "Showing the most recent saved wall times. Interactive data unavailable."),
);
import { compiler } from "./charts.mjs?v=ff195601d4a9";
async function loadData(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("Cannot load " + url);
  return response.json();
}
function switchRun(ids, select) {
  ids.forEach((id, index) => {
    $(id).onclick = () => {
      for (const key of ids) $(key).setAttribute("aria-pressed", key === id);
      select(index);
    };
  });
}
const sources = [
  "./compiler.json?v=ff195601d4a9",
  "./previous-compiler.json?v=ff195601d4a9",
  "./initial-compiler.json?v=ff195601d4a9",
];
Promise.all(sources.map(loadData))
  .then((data) => {
    switchRun(["speed", "prior", "initial"], (index) => {
      $("samples-link").href = sources[index];
      $("latency").innerHTML = compiler(data[index]);
    });
  })
  .catch(() => {
    $("samples-link").textContent = "View samples";
  });
import { archive } from "./archive.mjs?v=ff195601d4a9";
async function historyCharts() {
  const rows = await fetch("./archive.json?v=ff195601d4a9").then((r) => r.json());
  const families = archive(rows);
  const names = Array.from(families.keys());
  const target = $("archive-chart");
  function choose() {
    const name = names[family()];
    const buttons = Array.from(families.get(name).values()).map(
      ({ name, context, charts }, index) => {
        const button = document.createElement("button");
        button.textContent = name + " · " + charts.length;
        button.onclick = () => {
          buttons.forEach((b, i) =>
            b.setAttribute("aria-pressed", index === i),
          );
          const info = document.createElement("p");
          info.className = "fine";
          info.textContent = context;
          target.innerHTML = charts.join("");
          target.prepend(info);
        };
        return button;
      },
    );
    $("groups").replaceChildren(...buttons);
    buttons[0].click();
  }
  const family = picker(
    $("family"),
    names.map(
      (t) => t + " · " + rows.filter((row) => row.tool === t).length + " rows",
    ),
    choose,
  );
  choose();
}
historyCharts().catch(
  () =>
    ($("archive-chart").textContent =
      "Archive unavailable. View the original data below."),
);
