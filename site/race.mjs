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
