import { picker } from "./picker.mjs?v=59c8dece2fe2";
import { samples } from "./samples.mjs?v=59c8dece2fe2";
const $ = (id) => document.getElementById(id);
const editor = $("source");
const example = picker(
  $("example"),
  samples.map(([label]) => label),
  load,
);
import { gutter, highlight, checked, measurement } from "./view.mjs?v=59c8dece2fe2";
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
  if (!worker) worker = new Worker("./worker.mjs?v=59c8dece2fe2", { type: "module" });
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
import { metrics, laboratory, chartCsv } from "./charts.mjs?v=59c8dece2fe2";

async function benchmarks() {
  const suites = [
    {
      id: "general",
      file: "./commands.json?v=59c8dece2fe2",
      source: "main/tools",
      scope: "Oil and the native tools received the same arguments. Blood ran on the same inputs. Every output was checked before timing.",
    },
    {
      id: "run2",
      file: "./previous-run2.json?v=59c8dece2fe2",
      source: "main/tools",
      scope: "Run 2 of 3 with the same binaries and inputs. GNU du led on allocated disk space. Check All runs for the spread.",
    },
    {
      id: "run1",
      file: "./previous-run1.json?v=59c8dece2fe2",
      source: "main/tools",
      scope: "Run 1 of 3 after the ofd and oawk changes. We repeated all eleven comparisons to check variability in disk usage.",
    },
    {
      id: "prior-cli",
      file: "./previous-cli.json?v=59c8dece2fe2",
      source: "e6f9d87b510134cdc42cda6c3a374f5405d7f860/tools",
      scope: "The same commands and inputs before ofd began streaming large searches and oawk began processing rows in blocks.",
    },
    {
      id: "first-cli",
      file: "./previous-commands.json?v=59c8dece2fe2",
      source: "04c2886b801c80b3d5663218f284dad97fe6b955/tools",
      scope: "The first general CLI study used the same commands and inputs, before the changes to the five tools.",
    },
    {
      id: "current",
      file: "./results.json?v=59c8dece2fe2",
      source: "main/bench/programs",
      scope: "Focused Oil programs implement only the measured tasks. Other commands run their regular frontends.",
    },
    {
      id: "previous",
      file: "./previous-tools.json?v=59c8dece2fe2",
      source: "main/bench/programs",
      scope: "The same eleven tasks before the numbered search optimization. Each suite is a separate run on the same machine.",
    },
    {
      id: "baseline",
      file: "./initial-tools.json?v=59c8dece2fe2",
      source: "main/bench/programs",
      scope: "The first Oil programs used fixed queries. Each ran on the same input as Blood and the native tools.",
    },
  ];
  const studies = await Promise.all(suites.map(({ file }) => loadData(file)));
  let { results, environment } = studies[0];
  let suite = suites[0];
  switchRun(suites.map(({ id }) => id), (index) => {
    suite = suites[index];
    ({ results, environment } = studies[index]);
    $("raw").href = suite.file;
    $("tool-source").href = "https://github.com/nearbycoder/oil/tree/" + suite.source;
    $("scope").textContent = suite.scope;
    chart();
  });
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
import { compiler } from "./charts.mjs?v=59c8dece2fe2";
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
  "./compiler.json?v=59c8dece2fe2",
  "./previous-compiler.json?v=59c8dece2fe2",
  "./initial-compiler.json?v=59c8dece2fe2",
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
