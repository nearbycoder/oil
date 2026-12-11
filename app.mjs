import { picker } from "./picker.mjs?v=51e60ab089c2";
import { samples } from "./samples.mjs?v=51e60ab089c2";
const $ = (id) => document.getElementById(id);
const editor = $("source");
const example = picker(
  $("example"),
  samples.map(([label]) => label),
  load,
);
import { gutter, highlight, checked, measurement } from "./view.mjs?v=51e60ab089c2";
function color() {
  document.querySelector(".gutter").textContent = gutter(editor.value);
  $("color").innerHTML = highlight(editor.value);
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
      ? checked(latest)
      : "Execution stopped";
}
function resetWorker() {
  clearTimeout(timer);
  worker?.terminate();
  worker = null;
}
function run(action = "eval", initial = false) {
  clearTimeout(timer);
  if (timer) resetWorker();
  if (!worker) worker = new Worker("./worker.mjs?v=51e60ab089c2", { type: "module" });
  if (!initial) $("status").textContent = "Checking…";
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
if (editor.defaultValue === samples[0][2]) {
  editor.value = editor.defaultValue;
  run("eval", true);
} else load();
import { metrics, laboratory } from "./charts.mjs?v=51e60ab089c2";

async function benchmarks() {
  const files = [
    "./results.json?v=51e60ab089c2",
    "./previous-tools.json?v=51e60ab089c2",
    "./initial-tools.json?v=51e60ab089c2",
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
        : measurement(environment, spread);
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
  if (!$("chart").childElementCount) chart();
}
benchmarks().catch(
  () =>
    ($("measure").textContent =
      "Showing the most recent saved wall times. Interactive data unavailable."),
);
import { compiler } from "./charts.mjs?v=51e60ab089c2";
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
  "./compiler.json?v=51e60ab089c2",
  "./previous-compiler.json?v=51e60ab089c2",
  "./initial-compiler.json?v=51e60ab089c2",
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
import { archive, archiveLabels, archiveView } from "./archive.mjs?v=51e60ab089c2";
async function historyCharts() {
  const rows = await fetch("./archive.json?v=51e60ab089c2").then((r) => r.json());
  const families = archive(rows);
  const names = Array.from(families.keys());
  function display(groupIndex = 0) {
    const { buttons, html } = archiveView(
      families.get(names[family()]),
      groupIndex,
    );
    $("groups").innerHTML = buttons;
    $("archive-chart").innerHTML = html;
  }
  const family = picker($("family"), archiveLabels(rows), () => display());
  $("groups").onclick = (e) => {
    const button = e.target.closest("button");
    if (!button) return;
    const i = Array.from($("groups").children).indexOf(button);
    const group = families.get(names[family()]);
    for (const b of $("groups").children)
      b.setAttribute("aria-pressed", b === button);
    $("archive-chart").innerHTML = archiveView(group, i).html;
  };
  if (!$("groups").childElementCount) display();
}
historyCharts().catch(
  () =>
    $("archive-chart").childElementCount ||
    ($("archive-chart").textContent =
      "Archive unavailable. View the original data below."),
);
