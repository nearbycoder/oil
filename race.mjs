import { escapeHTML } from "./view.mjs?v=967db0a8d8e8";
// Race positions come from recorded finish times. Never add external timings to
// a measured field. The illustration assumes uniform work within each run.
const badges = {
  oil: ["oil", "#ffc459"],
  blood: ["B", "#ff5a62"],
  zig: ["Z", "#ffae46"],
  c: ["C", "#75aaff"],
  cpp: ["C++", "#8ec6ee"],
  rust: ["Rs", "#f3996c"],
  objc: ["Oc", "#fc9760"],
  swift: ["S", "#ff7941"],
  go: ["Go", "#51d6ef"],
  deno: ["D", "#e0ddf6"],
  node: ["N", "#84d379"],
  bun_compiled: ["Bc", "#f8d9b5"],
  bun: ["B", "#ffb3c5"],
  php_jit: ["Pj", "#b0aeff"],
  php: ["P", "#9796eb"],
  python: ["Py", "#ffe06b"],
  ruby: ["Rb", "#ff7150"],
  luajit: ["Lj", "#6a99fa"],
};

// Manual transcription of the graphic in the supplied post. Its input,
// hardware, versions, timing boundary and number of repetitions were not given.
export const reference = [
  ["blood", "Blood", 304.9],
  ["zig", "Zig", 379.5],
  ["c", "C", 391.5],
  ["rust", "Rust", 399.3],
  ["objc", "ObjC", 485.3],
  ["swift", "Swift", 494.7],
  ["go", "Go", 783.7],
  ["deno", "Deno", 821.7],
  ["node", "Node", 873.1],
  ["bun_compiled", "Bun Compiled", 1070],
  ["bun", "Bun", 1070],
  ["php_jit", "PHP JIT", 4980],
  ["php", "PHP", 12390],
  ["python", "Python", 24500],
  ["ruby", "Ruby", 35900],
].map(([id, name, median_ms]) => ({ id, name, median_ms }));

export function field(study) {
  const { environment, results, workload, schema, suite } = study;
  const legacy = suite === "legacy";
  if (
    schema !== "oil.levenshtein.v1" ||
    (!legacy && suite !== "modern") ||
    environment.timing !== (legacy ? "process" : "kernel") ||
    workload.words !== (legacy ? 88 : 72) ||
    workload.pairs !== (legacy ? 7656 : 2556) ||
    workload.checksum !== (legacy ? 7 : 554324) ||
    !Number.isSafeInteger(environment.runs) ||
    environment.runs < 1 ||
    results.length < 2 ||
    !results.some((r) => r.id === "oil") ||
    new Set(results.map((r) => r.id)).size !== results.length
  )
    throw Error("Unexpected Levenshtein field");
  for (const { id, median_ms, checksum, samples_ms } of results) {
    const samples = [...samples_ms].sort((a, b) => a - b);
    const k = Math.floor(samples.length / 2);
    const median =
      samples.length % 2 ? samples[k] : (samples[k - 1] + samples[k]) / 2;
    if (
      !Object.hasOwn(badges, id) ||
      samples.length !== environment.runs ||
      samples.some((t) => !Number.isFinite(t) || t <= 0) ||
      checksum !== workload.checksum ||
      !Number.isFinite(median_ms) ||
      Math.abs(median - median_ms) > 1e-6
    )
      throw Error("Unverified Levenshtein result for " + id);
  }
  return [...results].sort((a, b) => a.median_ms - b.median_ms);
}

export const firstFinish = 0.4;
export function elapsed(position, first, last) {
  if (position <= 0) return 0;
  if (position >= 1) return last;
  // Spend the first 40% at constant time scale. Speed up the long tail
  // on a common clock so a 36-second run stays watchable beside a 300 ms run.
  if (position < firstFinish) return (position / firstFinish) * first;
  return (
    first * Math.pow(last / first, (position - firstFinish) / (1 - firstFinish))
  );
}
export function progress(time, finish) {
  return Math.min(1, Math.max(0, time / finish));
}
export function duration(ms, digits = 2) {
  return ms >= 1000
    ? (ms / 1000).toFixed(ms >= 10000 ? 2 : 3) + " s"
    : ms.toFixed(digits) + " ms";
}

function lane(row, i, first, external) {
  const [code, color] = badges[row.id];
  const ms = row.median_ms;
  const formatted =
    external && row.id !== "oil"
      ? ms < 1000
        ? ms.toFixed(1) + " ms"
        : (ms / 1000).toFixed(2) + " s"
      : duration(ms);
  const mark =
    row.id === "oil"
      ? '<img src="./icon.svg?v=967db0a8d8e8" alt="" width="24" height="24">'
      : row.id === "blood"
        ? '<svg viewBox="0 0 20 22"><path fill="currentColor" stroke="none" d="M10 1C7 7 2.8 11.3 2.8 14.4a7.2 7.2 0 1 0 14.4 0C17.2 11.3 13 7 10 1Z"/></svg>'
        : code;
  return `<li class="racer${row.id === "oil" ? " is-oil" : ""}" data-origin="${external && row.id !== "oil" ? "reported" : "measured"}" data-ms="${ms}" style="--tint:${color}">
    <span class="race-id"><span class="race-rank" aria-hidden="true">${String(i + 1).padStart(2, "0")}</span>
    <span class="race-badge" aria-hidden="true">${mark}</span>${escapeHTML(row.name.toLowerCase())}</span>
    <span class="race-path" aria-hidden="true" style="--done:${progress(first, ms)}"><i><b></b></i></span>
    <span class="race-result">${formatted}</span>
  </li>`;
}
const shapes = {
  play: '<path fill="currentColor" stroke="none" d="M6 3.4q0-1 1-.5l14 8.3q1 .8 0 1.6L7 21.1q-1 .5-1-.5Z"/>',
  pause: '<path stroke-width="4" d="M8 5v14M16 5v14"/>',
  restart: '<path d="M4 4v6h6M4.2 10A8.5 8.5 0 1 1 5 17"/>',
  photo: '<path d="M3 19V5h18v14zM8 2v20M16 2v20M3 10h5m8 4h5"/>',
  flag: '<path d="M4 21V4c5-4 11 4 16 0v10c-5 4-11-4-16 0"/>',
};
function icon(key) {
  return `<svg aria-hidden="true" class="race-${key}" viewBox="0 0 24 24">${shapes[key]}</svg>`;
}

function board(rows, tag, caption, external = false) {
  const first = rows[0].median_ms;
  const last = rows.at(-1).median_ms;
  return `<figure class="race-board panel" data-course="${tag}" ${external ? "" : "hidden"}>
    <figcaption>
      <span>${caption}</span>
      <span class="race-timer" aria-hidden="true">${duration(first)}</span>
    </figcaption>
    <div class="race-controls">
      <button type="button" class="race-toggle" aria-label="Play race" disabled>${icon("play")}${icon("pause")}</button>
      <button type="button" class="race-again" aria-label="Restart race" title="Restart race" disabled>${icon("restart")}</button>
      <input type="range" min="0" max="1000" step="1" value="400" style="--time:40%" aria-label="Race timeline" aria-valuetext="${duration(first)} of ${duration(last)}" disabled>
      <button type="button" class="race-first" title="Pause at the first finish" disabled>${icon("photo")}First finish</button>
    </div>
    <div class="race-lanes">
      <div class="race-axis" aria-hidden="true"><span>Language</span><span class="race-scale"><span>Start</span><span>25%</span><span>50%</span><span>75%</span>${icon("flag")}</span><span>${external ? "Time" : "Median"}</span></div>
      <ol aria-label="${external ? "Oil measured separately alongside the original reported times" : "Median time by language"}">${rows.map((r, i) => lane(r, i, first, external)).join("")}</ol>
    </div>
  </figure>`;
}
export function raceHTML(legacy, modern) {
  if (legacy.suite !== "legacy" || modern.suite !== "modern")
    throw Error("Levenshtein files swapped");
  const full = field(legacy),
    kernel = field(modern);
  const oil = full.find((r) => r.id === "oil");
  // This illustrative view must never enter same-machine ranks or exports.
  const illustrated = [...reference, oil].sort(
    (a, b) => a.median_ms - b.median_ms,
  );
  const caption = (s) =>
    `<strong>${s.workload.words} words</strong> · ${s.workload.pairs.toLocaleString("en-US")} pairs`;
  const summary = (s, kernel) =>
    `<p class="race-summary" data-note="${s.suite}" hidden>${
      kernel
        ? "Only the calculation is timed. Each program checked each pair once and produced a sum of 554,324."
        : "Timing includes startup and every ordered pair. All programs reported 7,656 comparisons and a minimum distance of 7."
    }</p>`;
  const measured = (
    s,
    kernel,
  ) => `<div class="race-description" data-note="${s.suite}" hidden>
       <p class="fine">Medians from ${s.environment.runs} runs on one ${escapeHTML(s.environment.cpu)} core. Oil computes up to 32 cells at once by packing the differences between neighboring distances into one 64-bit word.</p>
       ${resources(kernel)}
     </div>`;
  function resources(kernel) {
    return `<div class="jump">
      <a class="link" href="https://github.com/nearbycoder/oil/tree/main/bench/levenshtein">Reproduce the race <svg><use href="#out"/></svg></a>
      <a class="link" href="${kernel ? "./levenshtein-kernel.json?v=967db0a8d8e8" : "./levenshtein.json?v=967db0a8d8e8"}" download>${kernel ? "Kernel samples" : "Full run samples"} <svg><use href="#download"/></svg></a>
    </div>`;
  }
  return `<div class="heading">
    <h2 id="race-title">Levenshtein <em>distance</em></h2>
    <div class="race-tabs" role="group" aria-label="Levenshtein workload">
      <button type="button" data-race="reference" aria-pressed="true" disabled>Blood + Oil</button>
      <button type="button" data-race="legacy" aria-pressed="false" disabled>Full run</button>
      <button type="button" data-race="modern" aria-pressed="false" disabled>Calculation only</button>
    </div>
  </div>
  <p class="race-summary" data-note="reference">Oil’s measured time joins the 15 times from Blood’s original chart. Its hardware and inputs are unknown. Choose <strong>Full run</strong> for a same-machine comparison.</p>
  ${summary(legacy, false)}${summary(modern, true)}
  ${board(illustrated, "reference", '<span class="race-origin"><strong>oil</strong> measured <span>·</span> others reported</span>', true)}
  ${board(full, "legacy", caption(legacy))}
  ${board(kernel, "modern", caption(modern))}
  <p class="race-key">Each drop moves at a steady pace on a shared clock. Playback speeds up after the first finish and repeats.</p>
  <div class="race-description" data-note="reference">
    <p class="fine">Oil’s ${duration(oil.median_ms)} is the median of ${legacy.environment.runs} full runs on ${legacy.workload.words} words. Blood’s 304.9 ms and the other reported times are shown as published. We couldn’t verify a Blood executable for this workload.</p>
    ${resources(false)}
  </div>
  ${measured(legacy, false)}${measured(modern, true)}`;
}
