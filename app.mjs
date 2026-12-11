import { picker } from "./picker.mjs?v=22121ac23f11";
import { samples } from "./samples.mjs?v=22121ac23f11";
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
  if (!worker) worker = new Worker("./worker.mjs?v=22121ac23f11", { type: "module" });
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
import { metrics, laboratory } from "./charts.mjs?v=22121ac23f11";

async function benchmarks() {
  const [current, initial] = await Promise.all(
    ["./results.json?v=22121ac23f11", "./initial-tools.json?v=22121ac23f11"].map(loadData),
  );
  let { results, environment } = current;
  switchRun("current", "baseline", (original) => {
    ({ results, environment } = original ? initial : current);
    $("scope").textContent = original
      ? "The first Oil programs used fixed queries. Each ran on the same input as Blood and the native tools."
      : "Five Oil commands, Blood and the native tools ran on identical inputs. Each output was checked before timing.";
    chart();
  });
  let spread = false;
  function chart() {
    $("chart").innerHTML = laboratory(results, metric(), spread);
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
  $("spread").onclick = () => {
    spread = !spread;
    $("spread").setAttribute("aria-pressed", spread);
    chart();
  };
  chart();
}
benchmarks().catch(
  () =>
    ($("chart").textContent =
      "Measurement data unavailable. See the lab report below."),
);
import { compiler } from "./charts.mjs?v=22121ac23f11";
async function loadData(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("Cannot load " + url);
  return response.json();
}
function switchRun(now, first, select) {
  [now, first].forEach((id) => {
    $(id).onclick = () => {
      for (const key of [now, first])
        $(key).setAttribute("aria-pressed", key === id);
      select(id === first);
    };
  });
}
const sources = ["./compiler.json?v=22121ac23f11", "./initial-compiler.json?v=22121ac23f11"];
Promise.all(sources.map(loadData))
  .then((data) => {
    switchRun("speed", "initial", (old) => {
      $("samples-link").href = sources[Number(old)];
      $("latency").innerHTML = compiler(data[Number(old)]);
    });
  })
  .catch(() => {
    $("samples-link").textContent = "View samples";
  });
import { archive } from "./archive.mjs?v=22121ac23f11";
async function historyCharts() {
  const rows = await fetch("./archive.json?v=22121ac23f11").then((r) => r.json());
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
