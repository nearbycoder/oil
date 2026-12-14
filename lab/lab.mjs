export function prefixFor(example, modules) {
  return (example.files ?? []).map(path => modules[path] + "\n").join("");
}

// The compiler reports an offset within the bundled UTF-8 source. The
// textarea uses UTF-16 indices within the caller and one-based line labels.
export function locate(prefix, source, offset) {
  const encode = new TextEncoder();
  const local = offset - encode.encode(prefix).length;
  const bytes = encode.encode(source);
  if (local < 0 || local > bytes.length) return null;
  let startByte = local;
  while ((bytes[startByte] & 192) === 128) startByte--;
  const before = new TextDecoder("utf-8", { ignoreBOM: true }).decode(bytes.subarray(0, startByte));
  const start = before.length;
  const token = source.slice(start).match(/^\w+|^./u)?.[0] ?? "";
  const lines = before.split("\n");
  return {
    line: lines.length, column: encode.encode(lines.at(-1)).length + 1,
    start, end: start + token.length,
  };
}

export function explain(message) {
  if (message === "missing effect")
    return "Declare the capability on the calling function. For print and write, add needs { stdout } after the return type.";
  if (message === "unknown function")
    return "Check the function name and included files. This target has no use imports or operating system services.";
  if (message === "unknown binding")
    return "Check the spelling and declare the name with let before using it in this block.";
  if (message === "possible division by zero")
    return "Guard the denominator with a branch like if n > 0 { 42 / n } else { 0 }.";
  if (message === "possible i64 overflow")
    return "Narrow the range before doing arithmetic. A cell_i64 read can be any signed word. To negate x, first rule out -9223372036854775808.";
  if (message.includes("overflow"))
    return "Show that the operands fit with a bound or guard. For intentional modular arithmetic, use a wrapping operation.";
  if (message === "missing export")
    return "Add fn main() -> unit to run the program, or export a pure function to check a module.";
  if (/^[^a-zA-Z]+$/.test(message)) return "The parser expected this token at the highlighted position.";
  return "Check the marked position and the expression just before it.";
}

export function search(items, query, group, available) {
  const words = query.toLowerCase().trim().split(/\s+/);
  return items.filter(item => {
    if (group && item.group !== group) return false;
    if (available && !item.example && !item.wasm) return false;
    const text = (item.group + " " + (item.path ?? "") + " " + item.signature).toLowerCase();
    return words.every(word => text.includes(word));
  });
}

// Only trusted compiler bytes are loaded on the page. Both compiler
// execution and program execution get fresh, independently timed workers.
export function stage(data, signal, timeout = data.compiler ? 3000 : 2000) {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const worker = new Worker(new URL("./worker.mjs?v=7189b22fe68e", import.meta.url), { type: "module" });
    function finish(callback, value) {
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
      worker.terminate();
      callback(value);
    }
    function abort() { finish(reject, signal.reason); }
    const timer = setTimeout(() => {
      const name = data.compiler ? "Compilation" : "Execution";
      finish(reject, new Error(name + " stopped after " + timeout / 1000 + " seconds."));
    }, timeout);
    signal.addEventListener("abort", abort);
    worker.onmessage = event => finish(resolve, event.data);
    worker.onerror = event => finish(reject, new Error(event.message || "Worker failed to load."));
    worker.onmessageerror = () => finish(reject, new Error("Worker response failed."));
    try {
      worker.postMessage(data);
    } catch (error) {
      finish(reject, error);
    }
  });
}
