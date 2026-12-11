import { picker } from "./picker.mjs";
import { samples } from "./samples.mjs";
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
        : /^(fn|if|else|let|in|with|fold|for|export|needs)$/.test(word)
          ? "kw"
          : /^(u64|bytes|bool|unit)$/.test(word)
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
  if (!worker) worker = new Worker("./worker.mjs", { type: "module" });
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
const labels = {
  count: "Sparse search",
  dense: "Dense search",
  find: "List .rs files",
  usage: "Disk usage",
  names: "JSON names",
  sum: "Column sum",
};
let unix = false;
async function benchmarks() {
  const { results } = await fetch("./results.json").then((r) => r.json());
  function chart() {
    const m = metric();
    $("rival").textContent = unix ? "Unix tools" : "Blood";
    $("unix").setAttribute("aria-pressed", unix);
    $("blood").setAttribute("aria-pressed", !unix);
    $("chart").innerHTML = Object.entries(results)
      .map(([key, { tools }]) => {
        const peer = Object.keys(tools).find(
          (t) => t !== "oil" && t.startsWith("b") !== unix,
        );
        const a = tools.oil.median[m],
          b = tools[peer].median[m],
          max = Math.max(a, b);
        const pct = Math.abs(100 * (a / b - 1));
        const bars = [a, b]
          .map((x) => '<span style="width:' + (100 * x) / max + '%"></span>')
          .join("");
        const vals = [a, b]
          .map((x) => (x / (m === 2 ? 1024 : 1)).toFixed(2))
          .join("<br>");
        return (
          '<div class="line"><div>' +
          labels[key] +
          "<small>vs " +
          peer +
          '</small></div><div class="bars">' +
          bars +
          '</div><div class="times">' +
          vals +
          '</div><div class="diff">' +
          pct.toFixed(pct < 1 ? 1 : 0) +
          "%<small>" +
          (a < b ? "lower" : "higher") +
          "</small></div></div>"
        );
      })
      .join("");
  }
  $("unix").onclick = () => {
    unix = true;
    chart();
  };
  $("blood").onclick = () => {
    unix = false;
    chart();
  };
  const metric = picker(
    $("metric"),
    ["Wall time (ms)", "CPU time (ms)", "Peak RSS (MiB)"],
    chart,
  );
  chart();
}
benchmarks().catch(
  () =>
    ($("chart").textContent =
      "Measurement data unavailable. See the lab report below."),
);
