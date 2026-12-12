import { escapeHTML } from "./view.mjs?v=01f5b8fe2bc1";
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
  const formatted = external
    ? ms < 1000
      ? ms.toFixed(1) + " ms"
      : (ms / 1000).toFixed(2) + " s"
    : duration(ms);
  const mark =
    row.id === "oil"
      ? '<img src="./icon.svg?v=01f5b8fe2bc1" alt="" width="24" height="24">'
      : code;
  return `<li class="racer${row.id === "oil" ? " is-oil" : ""}" data-ms="${ms}" style="--tint:${color}">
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
  return `<figure class="race-board panel" data-course="${tag}" ${tag === "modern" ? "hidden" : ""}>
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
      <div class="race-axis" aria-hidden="true"><span>Language</span><span class="race-scale"><span>Start</span><span>25%</span><span>50%</span><span>75%</span>${icon("flag")}</span><span>${external ? "Reported" : "Median"}</span></div>
      <ol aria-label="${external ? "Reported times from the original graphic" : "Median time by language"}">${rows.map((r, i) => lane(r, i, first, external)).join("")}</ol>
    </div>
  </figure>`;
}
export function raceHTML(legacy, modern) {
  if (legacy.suite !== "legacy" || modern.suite !== "modern")
    throw Error("Levenshtein files swapped");
  const full = field(legacy),
    kernel = field(modern);
  const caption = (s) =>
    `<strong>${s.workload.words} words</strong><span class="race-dot"> · </span>${s.workload.pairs.toLocaleString("en-US")} pairs`;
  const note = (
    s,
    hidden,
  ) => `<div class="race-description" data-note="${s.suite}" ${hidden ? "hidden" : ""}>
    <p class="fine">${
      s.suite === "legacy"
        ? "Timing includes startup and every ordered pair. Each program checked 7,656 pairs and reported a minimum distance of 7."
        : "Timing covers the distance calculation only. Each program checked each pair once and produced a sum of 554,324."
    }
    Medians from ${s.environment.runs} runs on one ${escapeHTML(s.environment.cpu)} core. Oil packs up to six cells into one integer and reuses reserved memory.</p>
    <div class="jump">
      <a class="link" href="https://github.com/nearbycoder/oil/tree/main/bench/levenshtein">Reproduce the race <svg><use href="#out"/></svg></a>
      <a class="link" href="${hidden ? "./levenshtein-kernel.json?v=01f5b8fe2bc1" : "./levenshtein.json?v=01f5b8fe2bc1"}" download>Raw samples <svg><use href="#download"/></svg></a>
    </div></div>`;
  return `<div class="heading">
    <h2 id="race-title">Levenshtein <em>distance</em></h2>
    <div class="race-tabs" role="group" aria-label="Levenshtein workload">
      <button type="button" data-race="legacy" aria-pressed="true" disabled>Full run</button>
      <button type="button" data-race="modern" aria-pressed="false" disabled>Calculation only</button>
    </div>
  </div>
  <p>How many single-character edits turn one word into another? Watch each language solve the same set of word pairs.</p>
  ${board(full, "legacy", caption(legacy))}
  ${board(kernel, "modern", caption(modern))}
  <p class="race-key">Drops show estimated progress from the recorded times. Press play at the first finish to follow the rest on an accelerated clock.</p>
  ${note(legacy, false)}${note(modern, true)}
  <details class="race-source"><summary>
    <span>Original race <span>15 languages</span></span>
    <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg>
  </summary>
    <p class="fine">This replay uses the times shown in the original graphic, including Blood at 304.9 ms. Its machine and input are unknown. Oil’s runs above were measured separately. We couldn’t verify a Blood build for this test.</p>
    ${board(reference, "reference", "<strong>Original graphic</strong> · Reference only", true)}
  </details>`;
}
