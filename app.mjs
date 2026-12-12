import { initRaces } from "./replay.mjs?v=01f5b8fe2bc1";
import { picker } from "./picker.mjs?v=01f5b8fe2bc1";
import { samples } from "./samples.mjs?v=01f5b8fe2bc1";
const $ = (id) => document.getElementById(id);
if ($("levenshtein")) initRaces($("levenshtein"));
const editor = $("source");
const example = picker(
  $("example"),
  samples.map(([label]) => label),
  load,
);
import { gutter, highlight, checked, measurement } from "./view.mjs?v=01f5b8fe2bc1";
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
  $("value").classList.toggle(
    "simple",
    !json && latest?.ok === true && latest.output.length <= 12,
  );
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
  if (!worker) worker = new Worker("./worker.mjs?v=01f5b8fe2bc1", { type: "module" });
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
import { metrics, laboratory, chartCsv } from "./charts.mjs?v=01f5b8fe2bc1";
import { suites } from "./studies.mjs?v=01f5b8fe2bc1";

async function benchmarks() {
  const studies = await Promise.all(suites.map(({ file }) => loadData(file)));
  let { results, environment } = studies[0];
  let suite = suites[0];
  picker(
    $("suite"),
    suites.map(({ label }) => label),
    (index) => {
      suite = suites[index];
      ({ results, environment } = studies[index]);
      $("raw").href = suite.file;
      $("tool-source").href =
        "https://github.com/nearbycoder/oil/tree/" + suite.source;
      $("scope").textContent = suite.scope;
      chart();
    },
  );
  let filter = "all";
  const filters = document.querySelectorAll("[data-tool]");
  for (const button of filters)
    button.onclick = () => {
      filter = button.dataset.tool;
      for (const option of filters)
        option.setAttribute("aria-pressed", button === option);
      chart();
    };
  let losses = false,
    spread = false,
    commands = false;
  function chart() {
    const rows = laboratory(
      results,
      metric(),
      spread,
      commands,
      filter,
      losses,
    );
    $("chart").innerHTML =
      rows ||
      '<p class="empty-chart">Oil has no higher values than Blood in this selection. Turn off “Behind Blood” to see all results.</p>';
    $("csv").disabled = !rows;
    $("spread").hidden = metric() === 3;
    $("measure").textContent =
      metric() === 3
        ? "Executable sizes exclude shared libraries. Repeated tasks can use the same binary."
        : measurement(environment, spread);
  }
  const metric = picker($("metric"), metrics, chart);
  $("losses").onclick = () => {
    losses = !losses;
    $("losses").setAttribute("aria-pressed", losses);
    chart();
  };
  $("csv").disabled = false;
  $("csv").onclick = () => {
    const csv = chartCsv(results, metric(), filter, losses, spread);
    const download = document.createElement("a");
    download.download = "oil-" + suite.id + "-" + filter + ".csv";
    download.href = URL.createObjectURL(
      new Blob([csv], { type: "text/csv;charset=utf-8" }),
    );
    download.click();
    setTimeout(() => URL.revokeObjectURL(download.href), 1000);
  };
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
import { compiler } from "./charts.mjs?v=01f5b8fe2bc1";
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
const hostedMarkup = $("checks").innerHTML;
const hostedScope = $("check-scope").textContent;
switchRun(["hosted-checks", "pure-checks"], (pure) => {
  $("checks").innerHTML = pure ? $("pure-results").innerHTML : hostedMarkup;
  $("check-scope").textContent = pure
    ? "Self-hosted Oil, using Linux system calls. Native x64 and emulated ARM64 matched the same number of cases. Includes expected errors."
    : hostedScope;
  $("case-results").href = pure ? "./standalone-x64.json?v=01f5b8fe2bc1" : "./conformance.json?v=01f5b8fe2bc1";
  $("arm-results").hidden = !pure;
});
const sources = [
  "./compiler.json?v=01f5b8fe2bc1",
  "./previous-compiler.json?v=01f5b8fe2bc1",
  "./initial-compiler.json?v=01f5b8fe2bc1",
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

const x64 = $("commands").textContent;
const arm64 = x64.replace("oil-linux-x64", "oil-linux-arm64");
const reference = [
  "git clone https://github.com/nearbycoder/oil.git",
  "cd oil",
  "cargo build --release --locked",
  "./target/release/oil run examples/flight.oil",
  "./target/release/oil check examples/server.oil --json",
].join("\n");
switchRun(["x64", "arm64", "reference"], (i) => {
  $("commands").textContent = [x64, arm64, reference][i];
});

// Delegation keeps the plots interactive when a different compiler run loads.
function inspect(plot, index) {
  const points = plot.querySelectorAll("i");
  index = Math.max(0, Math.min(points.length - 1, index));
  const point = points[index];
  const text = "Run " + (index + 1) + " · " + point.dataset.ms + " ms";
  plot.setAttribute("aria-valuenow", index + 1);
  plot.setAttribute("aria-valuetext", text);
  plot.querySelector(".probe").textContent = text;
  plot.style.setProperty("--x", point.style.left);
  plot.style.setProperty("--y", point.style.top);
}
function probe(event) {
  const plot = event.target.closest(".plot");
  if (!plot) return;
  const bounds = plot.getBoundingClientRect();
  inspect(
    plot,
    Math.round(
      ((event.clientX - bounds.left) / bounds.width) *
        (plot.getAttribute("aria-valuemax") - 1),
    ),
  );
}
$("latency").addEventListener("pointermove", probe);
$("latency").addEventListener("pointerdown", probe);
$("latency").addEventListener("focusin", (event) => {
  const plot = event.target.closest(".plot");
  if (plot) inspect(plot, plot.getAttribute("aria-valuenow") - 1);
});
$("latency").addEventListener("keydown", (event) => {
  const plot = event.target.closest(".plot");
  if (!plot) return;
  const current = plot.getAttribute("aria-valuenow") - 1;
  const step = {
    ArrowLeft: -1,
    ArrowRight: 1,
    ArrowUp: 1,
    ArrowDown: -1,
    Home: -Infinity,
    End: Infinity,
  }[event.key];
  if (step === undefined) return;
  event.preventDefault();
  inspect(plot, current + step);
});
