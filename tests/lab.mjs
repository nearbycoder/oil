// Usage: node tests/lab.mjs <staged Pages directory> [--browser]
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { Worker } from "node:worker_threads";

const root = resolve(process.argv[2]);
const path = file => join(root, "lab", file);
const read = file => readFileSync(path(file), "utf8");
const { examples } = await import(pathToFileURL(path("examples.mjs")));
const { locate, prefixFor, search, stage } = await import(pathToFileURL(path("lab.mjs")));
const modules = JSON.parse(read("modules.json"));
const library = JSON.parse(read("library.json"));
const compiler = new WebAssembly.Module(readFileSync(path("compiler.wasm")));
const version = readFileSync(join(root, "version.txt"), "utf8").trim().slice(0, 12);
assert.deepEqual(WebAssembly.Module.imports(compiler), []);
assert.match(read("index.html"), /Oil v\d+\.\d+\.\d+/);
assert(read("lab.mjs").includes("worker.mjs?v=" + version));
assert(read("app.mjs").includes("compiler.wasm?v=" + version));
assert(read("worker.mjs").includes("host.mjs?v=" + version));
assert.equal(read("host.mjs"), readFileSync("bootstrap/examples/wasm-compiler/host.mjs", "utf8"));
for (const [name, source] of Object.entries(modules))
  assert.equal(source, readFileSync("bootstrap/lib/" + name, "utf8"));

assert(library.length > 1000);
assert(!library.some(item => item.name === "main" || item.name.startsWith("_")));
assert(search(library, "portable_write_u16be native", "portable", true)
  .some(item => item.example === "packet" && item.signature.endsWith("needs { native }")));
assert(search(library, "iter_classify", "iter", false)[0].signature.includes("fn(u64) -> bool"));
assert(search(library, "print", "builtins", true).some(item => item.signature.includes("bytes")));
assert.deepEqual(search(library, "cell_i64", "builtins", true).map(item => item.signature), [
  "cell_i64(u64) -> i64 needs { native }",
  "put_cell_i64(u64, i64) -> i64 needs { native }",
]);
assert(search(library, "monotonic_ms", "builtins", false).length);
assert.equal(search(library, "monotonic_ms", "builtins", true).length, 0);
assert.equal(search(library, "nonexistent_name", "", false).length, 0);

// Bridge Node's worker_threads to the very same disposable module worker
// used by the page. An accidental infinite loop must not hang the Pages build.
globalThis.Worker = class {
  constructor(url) {
    this.worker = new Worker(`
      const { parentPort, workerData } = require("node:worker_threads");
      globalThis.postMessage = (...args) => parentPort.postMessage(...args);
      import(workerData).then(() => parentPort.on("message", data => onmessage({ data })));
    `, { eval: true, workerData: url.href });
    this.worker.on("message", data => this.onmessage({ data }));
    this.worker.on("error", error => this.onerror(error));
  }
  postMessage(data) { this.worker.postMessage(data); }
  terminate() { this.worker.terminate(); }
};

const { signal } = new AbortController();
async function compile(source) {
  const result = await stage({ compiler, source }, signal);
  assert(!result.error, result.error + " at " + result.offset);
  assert(WebAssembly.validate(result.bytes));
  return result.bytes;
}
const rotated = x => `Start  (${x}, -24)\nTurn   (24, ${x})\n`;
const expected = {
  readings: "Stop 0: 42 waiting\nStop 1: closed\nStop 2: 0 waiting\n",
  packing: "Crates required  4\nPieces ordered   42\n",
  hello: "Hello, Oil!  42\n", records: "2 · stops 8\n2 · stops 12\n",
  options: "0\nmissing\n42\nout of range\n", hex: "deadbeef\n", text: "Prefix matched\n2\n",
  map: "0\nabsent\n", packet: "1\n2\n258\n", stream: "258\n", time: "42\n",
};
for (const example of examples) {
  let source = prefixFor(example, modules) + example.source;
  if (example.id === "readings")
    assert.equal(example.source, readFileSync("bootstrap/examples/readings/src/main.oil", "utf8").trim());
  if (example.id === "effect") {
    const { error, offset } = await stage({ compiler, source }, signal);
    assert.equal(error, "missing effect");
    assert.equal(offset, source.indexOf("print"));
    source = source.replace("unit", "unit needs { stdout }");
    expected.effect = "Ready for takeoff\n";
  }
  const bytes = await compile(source);
  const result = await stage({ bytes, input: example.initial }, signal);
  assert(!result.error, example.id + " " + result.error);
  if (example.id === "contours") {
    assert.equal(result.frame.length, 128 * 96 * 4);
    assert.deepEqual([...result.frame.slice(0, 4)], [255, 198, 104, 255]);
    const changed = await stage({ bytes, input: 98 }, signal);
    assert.notDeepEqual(changed.frame, result.frame);
  } else if (example.id === "turn") {
    for (const input of [example.initial, -100, example.min, -1, 0, 1, example.max, 100]) {
      const x = Math.max(-36, Math.min(36, input));
      const { frame, stdout } = input === example.initial ? result : await stage({ bytes, input }, signal);
      assert.equal(new TextDecoder().decode(stdout), rotated(x));
      const pixel = (dx, dy) => {
        const p = 4 * ((48 + dy) * 128 + 64 + dx);
        return [...frame.slice(p, p + 4)];
      };
      assert.deepEqual(pixel(x, -24), [255, 169, 80, 255]);
      assert.deepEqual(pixel(24, x), [97, 235, 208, 255]);
      assert.deepEqual(pixel(0, 0), [248, 249, 255, 255]);
    }
  } else {
    assert.equal(new TextDecoder().decode(result.stdout), expected[example.id], example.id);
  }
}
const prefix = modules["ascii.oil"] + "\n";
const caller = 'fn main() -> unit needs { stdout } {\n    write("🌿é"); print(unknown)\n}';
const bad = await stage({ compiler, source: prefix + caller }, signal);
assert.equal(bad.error, "unknown binding");
const point = locate(prefix, caller, bad.offset);
assert.equal(point.line, 2);
assert.equal(point.column, Buffer.byteLength('    write("🌿é"); print(') + 1);
assert.equal(caller.slice(point.start, point.end), "unknown");
const eof = locate("", "é\n", 3);
assert.deepEqual(eof, { line: 2, column: 1, start: 2, end: 2 });
const noisy = await compile("fn main() -> unit needs { stdout } { for i in range(20000) { print(i) } }");
assert.match((await stage({ bytes: noisy }, signal)).error, /16 KiB/);
const trap = await compile('fn main() -> unit needs { native } { let t = fault("stop", 0); }');
assert((await stage({ bytes: trap }, signal)).error);
const loop = await compile("fn main() -> unit { while true {} }");
await assert.rejects(stage({ bytes: loop }, signal, 300), /Execution stopped/);
const cancel = new AbortController();
const running = stage({ bytes: loop }, cancel.signal);
cancel.abort();
await assert.rejects(running, { name: "AbortError" });
assert(!(await stage({ bytes: await compile("fn main() -> unit {}") }, signal)).error);

console.log(`Verified Oil Wasm --runtime, ${examples.length} lab lessons, diagnostics, limits and ${library.length} signatures`);

if (process.argv.includes("--browser")) {
  const { chromium } = createRequire(import.meta.url)("playwright");
  const browser = await chromium.launch();
  try {
    for (const width of [1440, 390, 320]) {
      const page = await browser.newPage({ viewport: { width, height: 900 } });
      const errors = [];
      page.on("pageerror", error => errors.push(error.message));
      await page.context().route("**/*", route => {
        const url = new URL(route.request().url());
        const file = url.pathname.slice("/oil/".length) + (url.pathname.endsWith("/") ? "index.html" : "");
        if (url.origin !== "https://oil.invalid" || !url.pathname.startsWith("/oil/") ||
            !existsSync(join(root, file))) {
          errors.push(url.href);
          return route.abort();
        }
        return route.fulfill({ path: join(root, file) });
      });
      await page.goto("https://oil.invalid/oil/lab/");
      await page.waitForSelector("#frame:visible");
      await page.waitForSelector("#results li");
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      const map = await page.locator("#frame").evaluate(canvas => canvas.toDataURL());
      await page.press("#slider", "End");
      await page.waitForFunction(before => {
        const frame = document.querySelector("#frame");
        return !frame.hidden && frame.toDataURL() !== before;
      }, map);
      assert.equal(await page.inputValue("#slider"), "100");
      await page.selectOption("#example", "turn");
      for (const [key, x] of [[null, -18], ["Home", -36], ["End", 36]]) {
        if (key) await page.press("#slider", key);
        await page.waitForFunction(text => document.getElementById("stdout").textContent === text, rotated(x));
        assert.equal(await page.inputValue("#slider"), String(x));
        assert(await page.isVisible("#frame"));
      }
      await page.selectOption("#example", "packing");
      assert.equal(await page.getAttribute("#slider", "min"), "0");
      assert.equal(await page.getAttribute("#slider", "max"), "100");
      await page.waitForFunction(text => document.getElementById("stdout").textContent === text, expected.packing);
      await page.selectOption("#example", "readings");
      await page.waitForFunction(text => document.getElementById("stdout").textContent === text, expected.readings);
      const source = await page.inputValue("#source");
      await page.fill("#source", source.replace("none, some(0)", "some(9), some(0)"));
      await page.waitForSelector("#status:text('Checked')");
      await page.press("#source", "Control+Enter");
      await page.waitForFunction(text => document.getElementById("stdout").textContent === text,
        expected.readings.replace("closed", "9 waiting"));
      await page.selectOption("#example", "effect");
      await page.click("#jump");
      assert.equal(await page.locator("#source").evaluate(el => el.value.slice(el.selectionStart, el.selectionEnd)), "print");
      await page.fill("#source", 'fn main() -> unit needs { stdout } { print("ok") }');
      await page.waitForSelector("#status:text('Checked')");
      await page.press("#source", "Control+Enter");
      await page.waitForSelector("#stdout:visible");
      assert.equal(await page.textContent("#stdout"), "ok\n");
      await page.fill("#search", "portable_write_u16be");
      await page.check("#available");
      await page.click("#results button");
      await page.waitForSelector("#stdout:visible");
      assert.equal(await page.textContent("#stdout"), expected.packet);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      if (width === 1440) {
        const saving = page.waitForEvent("download");
        await page.click("#save");
        const downloaded = await saving;
        const packet = examples.find(item => item.id === "packet");
        assert.equal(downloaded.suggestedFilename(), "packet.oil");
        assert.equal(readFileSync(await downloaded.path(), "utf8"), prefixFor(packet, modules) + packet.source);
        await page.fill("#source", "fn main() -> unit { while true {} }");
        await page.click("#run");
        await page.waitForSelector("#status:text('Running')");
        await page.click("#run");
        await page.waitForSelector("#status:text('Stopped')");
        await page.click("#reset");
        await page.waitForSelector("#stdout:visible");
        assert.equal(await page.textContent("#stdout"), expected.packet);
      }
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log("Verified lab interaction in Chromium at 1440, 390 and 320 px");
  } finally {
    await browser.close();
  }
}
