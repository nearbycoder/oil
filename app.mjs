import { initRaces } from "./replay.mjs?v=8d619073d4ea";
import { picker } from "./picker.mjs?v=8d619073d4ea";
import { samples, cut, camera, surface, easing } from "./samples.mjs?v=8d619073d4ea";
import { cutControl } from "./cut.mjs?v=8d619073d4ea";
import { surfaceControl } from "./surface.mjs?v=8d619073d4ea";
import { easingControl } from "./easing.mjs?v=8d619073d4ea";
const $ = (id) => document.getElementById(id);
const platforms = [...document.querySelectorAll(".install .runs button")].map(b => b.id);
switchRun(platforms, (index) => {
  platforms.forEach((id, i) => { $("setup-" + id).hidden = i !== index; });
});
const requestedPlatform = new URLSearchParams(location.search).get("platform");
if (platforms.includes(requestedPlatform)) $(requestedPlatform).click();
for (const [button, id] of [
  ["copy-result", "value"],
  ...platforms.map((id) => ["copy-" + id, "commands-" + id]),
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
if ($("levenshtein")) initRaces($("levenshtein"));
const editor = $("source");
const example = picker(
  $("example"),
  samples.map(([label]) => label),
  load,
);
import { gutter, highlight, checked, measurement } from "./view.mjs?v=8d619073d4ea";
const syncCut = cutControl($, run);
const syncSurface = surfaceControl($, run);
const syncEasing = easingControl($, run);
function color() {
  syncCut(samples[example()]);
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
  syncSurface(samples[example()], latest);
  syncEasing(samples[example()], latest);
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
  if (worker) {
    worker.onmessage = worker.onerror = null;
    worker.terminate();
  }
  worker = null;
  timer = null;
}
function run(action = "eval", initial = false) {
  if (timer) resetWorker();
  const withEasing = samples[example()] === easing;
  const loading = !worker || withEasing;
  if (!worker) worker = new Worker("./worker.mjs?v=8d619073d4ea", { type: "module" });
  if (!initial) $("status").textContent = "Checking…";
  const fail = (message) => {
    resetWorker();
    latest = { ok: false, diagnostics: [{ code: "Web", message }] };
    show();
  };
  const executionTimer = () => setTimeout(
    () => fail("Time limit reached. Try a smaller program."),
    4000,
  );
  // Allow time to fetch the compiler and the optional camera library.
  timer = loading
    ? setTimeout(() => fail("Oil took too long to load. Run again to retry."), 30000)
    : executionTimer();
  worker.onerror = () =>
    fail("Unable to load Oil. Reload the page and try again.");
  worker.onmessage = ({ data }) => {
    clearTimeout(timer);
    if (data.loaded) {
      timer = executionTimer();
      return;
    }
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
  worker.postMessage({ source: editor.value, action, withEasing, notifyLoaded: loading });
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
  if (timer) resetWorker();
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
const requestedExample = new URLSearchParams(location.search).get("example");
const requestedIndex = samples.indexOf({ cut, camera, surface, easing }[requestedExample]);
if (requestedIndex >= 0) {
  example.restore(requestedIndex);
  load();
} else if (editor.defaultValue === samples[0][2]) {
  editor.value = editor.defaultValue;
  run("eval", true);
} else load();
import { metrics, laboratory, chartCsv, chartControls, pipeRounds, commandSuite } from "./charts.mjs?v=8d619073d4ea";
import { suites, requestedStudy } from "./studies.mjs?v=8d619073d4ea";
import { onDemand } from "./requests.mjs?v=8d619073d4ea";

function benchmarks() {
  let study,
    current = 0;
  // Both static studies share the queue so opening either cancels pending
  // lab updates. Nonnegative indexes still refer to the archive in suites.
  const matched = -2, apple = -1;
  const selectStudy = onDemand((index) => index < 0 ? null : loadData(suites[index].file), {
    pending(index) {
      $("command-study").hidden = index !== matched;
      $("apple-study").hidden = index !== apple;
      $("study-lab").hidden = $("metric").hidden = index < 0;
      if (index < 0) return;
      $("chart").setAttribute("aria-busy", "true");
      $("retry-study").hidden = true;
      if (index !== current)
        $("scope").textContent =
          "Loading " +
          suites[index].label +
          "… Showing " +
          suites[current].label +
          ".";
    },
    display(index, data) {
      if (index < 0) return;
      const piped = data.environment.suite === "streams";
      const counts = piped ? pipeRounds(data) : "";
      const available = chartControls(data.results, filter, losses);
      // The initial HTML contains only the default run. Validate the
      // requested plot before changing the active filters and controls.
      chart(data, index !== current || !!study || !$("chart").childElementCount, available);
      filter = available.filter;
      losses = available.losses;
      for (const button of filters) {
        const name = button.dataset.tool;
        button.hidden = name !== "all" && !available.tools.has(name);
        button.setAttribute("aria-pressed", name === filter);
      }
      document.querySelector(".families").classList.toggle("extended", available.tools.size > 5);
      document.querySelector("#study-lab .legend .keys .blood").hidden = !available.blood;
      $("losses").hidden = !available.blood;
      for (const button of comparisons)
        button.setAttribute("aria-pressed", losses === button.dataset.behind);
      study = data;
      current = index;
      const suite = suites[index];
      $("pure-rounds").hidden = piped;
      $("pipe-rounds").hidden = !piped;
      if (piped) {
        $("pipe-rounds").querySelector("ol").innerHTML = counts;
        $("pipe-rounds").querySelector("a").href = suite.file;
      }
      $("raw").href = suite.file;
      $("tool-source").href =
        "https://github.com/nearbycoder/oil/tree/" + suite.source;
      $("scope").textContent = suite.scope;
      $("chart").setAttribute("aria-busy", "false");
      for (const button of controls) button.disabled = false;
    },
    failed(index) {
      suitePicker.restore(current - matched);
      $("chart").setAttribute("aria-busy", "false");
      $("scope").textContent =
        "Couldn’t load " +
        suites[index].label +
        ". Showing " +
        suites[current].label +
        ".";
      $("retry-study").hidden = false;
      $("retry-study").onclick = () => {
        suitePicker.restore(index - matched);
        selectStudy(index);
      };
    },
  });
  const suitePicker = picker(
    $("suite"),
    [commandSuite, "Apple M6 · 19", ...suites.map(({ label }) => label)],
    index => selectStudy(index + matched),
  );
  const featured = document.querySelector('.highlights a[href="#benchmarks"]');
  if (featured) featured.onclick = () => {
    suitePicker.restore(0);
    selectStudy(matched);
    $("latest-run").click();
    $("latest-peers").click();
  };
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
  function chart({ results, environment } = study, redraw = true, selection = { filter, losses }) {
    const rows = laboratory(
      results,
      metric(),
      spread,
      commands,
      selection.filter,
      selection.losses,
    );
    const caption =
      metric() === 3
        ? "Executable sizes exclude shared libraries. Repeated tasks can use the same binary."
        : measurement(environment, spread);
    if (redraw) {
      const peer = selection.losses === "native" ? "native tools" : "Blood";
      $("chart").innerHTML =
        rows ||
        `<p class="empty-chart">Oil has no higher values than ${peer} in this selection. Clear the filter to see all results.</p>`;
    }
    $("csv").disabled = !rows;
    $("spread").hidden = metric() === 3;
    $("measure").textContent = caption;
  }
  const metric = picker($("metric"), metrics, () => chart());
  const controls = document.querySelectorAll(
    "#metric button, [data-tool], #spread, [data-behind], #arguments",
  );
  const comparisons = document.querySelectorAll("[data-behind]");
  for (const button of comparisons)
    button.onclick = () => {
      losses = losses === button.dataset.behind ? false : button.dataset.behind;
      for (const option of comparisons)
        option.setAttribute("aria-pressed", losses === option.dataset.behind);
      chart();
    };
  $("csv").onclick = () => {
    const csv = chartCsv(study.results, metric(), filter, losses, spread);
    const download = document.createElement("a");
    download.download = "oil-" + suites[current].id + "-" + filter + ".csv";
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
  for (const button of controls) button.disabled = true;
  const requested = new URLSearchParams(location.search).get("suite");
  const initial = requested === "apple" ? apple : requestedStudy(location.search);
  if (initial === apple || requested === suites[initial].id) {
    suitePicker.restore(initial - matched);
    selectStudy(initial);
  }
}
benchmarks();
import { compiler } from "./charts.mjs?v=8d619073d4ea";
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
const buildViews = ["build-revisions", "build-callers", "build-order"];
const buildSamples = ["build-samples", "callers-samples", "order-samples"];
function switchPanels(ids) {
  switchRun(ids, (selected) => {
    ids.forEach((id, index) => {
      $(id + "-view").hidden = index !== selected;
    });
  });
}
switchPanels(["latest-run", "followup-run", "original-run", "inputs-run"]);
// Each version has two runs. Keep the run and the slower-results filter
// selected when changing versions.
function showAppleRun() {
  const version = $("apple-versions").querySelector('[aria-pressed="true"]');
  const run = $("apple-runs").querySelector('[aria-pressed="true"]');
  const views = run.getAttribute("aria-controls").split(" ");
  const selected = version.getAttribute("aria-controls").split(" ").find(id => views.includes(id));
  for (const panel of $("apple-study").querySelectorAll(".panel"))
    panel.hidden = panel.id !== selected;
  for (const item of $("apple-study").querySelectorAll("[data-apple]"))
    item.hidden = item.dataset.apple !== version.id;
}
for (const group of $("apple-study").querySelectorAll(".runs"))
  switchRun([...group.querySelectorAll("button")].map(button => button.id), showAppleRun);
const appleLosses = $("apple-losses");
appleLosses.onclick = () => {
  const onlyLosses = appleLosses.getAttribute("aria-pressed") !== "true";
  appleLosses.setAttribute("aria-pressed", onlyLosses);
  for (const line of $("apple-study").querySelectorAll(".line"))
    line.hidden = onlyLosses && !line.querySelector(".behind, .uncertain");
};
for (const group of document.querySelectorAll("#inputs-run-view .runs"))
  switchPanels([...group.querySelectorAll("button")].map(button => button.id));
const loadInputs = onDemand(async () => {
  const [module, data] = await Promise.all([import("./inputs.mjs?v=8d619073d4ea"), loadData("./command-inputs.json?v=8d619073d4ea")]);
  return module.inputPlots(data);
}, {
  pending() {
    $("inputs-retry").hidden = true;
    $("inputs-status").textContent = "Loading command workloads…";
  },
  display(_, plots) {
    for (const [id, plot] of Object.entries(plots)) $(id + "-results").innerHTML = plot;
    $("inputs-status").textContent = "";
  },
  failed() {
    $("inputs-status").textContent = "Couldn’t load the command workloads.";
    $("inputs-retry").hidden = false;
  },
});
const showInputs = () => loadInputs("workloads");
$("inputs-run").addEventListener("click", showInputs, { once: true });
$("inputs-retry").onclick = showInputs;
switchPanels(["latest-peers", "latest-changes"]);
switchPanels(["followup-changes", "followup-peers"]);
switchPanels(["command-peers", "command-changes"]);
switchPanels(["reuse-study", "process-study"]);
switchPanels(["reuse-total", "reuse-cold", "reuse-repeat", "reuse-edit", "reuse-resize", "reuse-error", "reuse-repair"]);
switchPanels(["edit-total", "edit-cold", "edit-warm", "edit-invalid", "edit-recovery"]);
switchPanels(["cost-default", "cost-steps", "cost-map", "cost-batch", "cost-reader", "cost-review"]);
// Load the compact statistics only when the regression study is opened.
const reviewButtons = [...document.querySelectorAll("#review-workloads button")];
const reviewStudies = ["records", "first", "combined", "earlier"];
const baselines = ["1462112e", "15cafea7"];
let revision = reviewStudies[0], baseline = baselines[0], review = "tools-x64";
function reviewGroup() {
  if (revision === "earlier") return "earlier";
  return revision === "combined" ? baseline : revision + "-" + baseline;
}
const loadReview = onDemand(async () => {
  const [module, data] = await Promise.all([import("./signed.mjs?v=8d619073d4ea"), loadData("./signed-cost.json?v=8d619073d4ea")]);
  return module.signedPlots(data);
}, {
  pending() {
    $("review-retry").hidden = true;
    $("review-results").textContent = "Loading comparisons…";
  },
  display(_, plots) {
    $("review-results").innerHTML = plots[reviewGroup()][review];
  },
  failed() {
    $("review-results").textContent = "Couldn’t load the paired build results.";
    $("review-retry").hidden = false;
  },
});
const showReview = () => loadReview("builds");
$("cost-review").addEventListener("click", showReview);
$("review-retry").onclick = showReview;
switchRun(reviewButtons.map(b => b.id), index => {
  review = reviewButtons[index].id.slice("review-".length);
  const note = revision !== "earlier" ? "combined" : review.includes("-") ? "default" : review;
  for (const group of ["combined", "focus", "default", "steps", "signed"])
    $("review-" + group + "-note").hidden = group !== note;
  showReview();
});
function showComparison() {
  const earlier = revision === "earlier";
  $("review-baselines").hidden = earlier;
  $("review-pairs").textContent = revision === "first" ? "61" : "201";
  for (const id of reviewStudies) $("review-" + id + "-links").hidden = id !== revision;
  for (const intro of document.querySelectorAll("#cost-review-view [id$='-intro']"))
    intro.hidden = intro.id !== "review-" + reviewGroup() + "-intro";
  for (const id of ["review-focus", "review-steps", "review-signed"])
    $(id).hidden = !earlier;
  // Keep the workload and target when switching candidates or baselines.
  const next = earlier ? "focus" : review.includes("-") ? review : "tools-x64";
  $("review-" + next).click();
}
switchRun(reviewStudies.map(id => "review-" + id), index => {
  revision = reviewStudies[index];
  showComparison();
});
switchRun(baselines.map(id => "review-" + id), index => {
  baseline = baselines[index];
  showComparison();
});
switchPanels(["reader-x64", "reader-arm64", "reader-check"]);
switchPanels(["cost-tools-x64", "cost-tools-arm64", "cost-generated-x64", "cost-generated-arm64"]);
switchPanels(["cost-bd2505a", "cost-6ffb722", "cost-5a3682a", "cost-a2fec08", "cost-1e0e261"]);
switchPanels(["cost-mapped", "cost-plain"]);
switchPanels(["updates-builds", "parser-builds", "latest-builds", "earlier-builds"]);
switchPanels(["updates-callees", "updates-callers"]);
switchPanels(["parser-callees", "parser-callers"]);
switchPanels(["latest-callees", "latest-callers"]);
switchPanels(["updates-apps", "parser-apps", "projects", "busy", "early"]);
switchRun(buildViews, (selected) => {
  buildViews.forEach((id, index) => {
    $(id + "-view").hidden = index !== selected;
    $(buildSamples[index]).hidden = index !== selected;
  });
});
const pureMarkup = $("checks").innerHTML;
const pureScope = $("check-scope").textContent;
switchRun(["pure-checks", "hosted-checks"], (hosted) => {
  $("checks").innerHTML = hosted ? $("hosted-results").innerHTML : pureMarkup;
  $("check-scope").textContent = hosted
    ? "Oil frontends with C engines. Each case compares stdout and exit status against a native command. Coverage is selective."
    : pureScope;
  $("case-results").href = hosted
    ? "./conformance.json?v=8d619073d4ea"
    : "./standalone-x64.json?v=8d619073d4ea";
  $("arm-results").hidden = !!hosted;
});
const sources = [
  "./compiler.json?v=8d619073d4ea",
  "./previous-compiler.json?v=8d619073d4ea",
  "./initial-compiler.json?v=8d619073d4ea",
];
const speedButtons = ["speed", "prior", "initial"];
const firstPlot = $("latency").innerHTML;
let plotted = 0;
const getTimings = onDemand(
  async (index) =>
    index === 0 && firstPlot
      ? firstPlot
      : compiler(await loadData(sources[index])),
  {
    pending() {
      $("latency").setAttribute("aria-busy", "true");
      $("timing-status").textContent = "Loading samples…";
    },
    display(index, plot) {
      $("samples-link").href = sources[index];
      $("latency").innerHTML = plot;
      plotted = index;
      $("latency").setAttribute("aria-busy", "false");
      $("timing-status").textContent = "";
    },
    failed() {
      speedButtons.forEach((id, i) =>
        $(id).setAttribute("aria-pressed", i === plotted),
      );
      $("latency").setAttribute("aria-busy", "false");
      $("timing-status").textContent =
        "Couldn’t load samples. Choose the run again to retry.";
    },
  },
);
switchRun(speedButtons, getTimings);
if (!firstPlot) getTimings(0);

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
