// Include a readable first frame even on slow connections. Version every
// local import, fetch, worker and stylesheet together on each deployment.
import { readFileSync, writeFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import assert from "node:assert/strict";
import { laboratory, compiler } from "../site/charts.mjs";

const dir = resolve(process.argv[2]);
const read = (name) => readFileSync(resolve(dir, name), "utf8");
const version = read("version.txt").trim().slice(0, 12);
const files = readdirSync(dir);
const first = laboratory(JSON.parse(read("results.json")).results, 0, false);
const timings = compiler(JSON.parse(read("compiler.json")));
for (const name of ["ogrep", "ofd", "odu", "ojq", "oawk"])
  assert.ok(first.includes("<span>" + name + "</span>"));
for (const name of files.filter((f) => /\.(html|mjs|css)$/.test(f))) {
  let text = read(name);
  if (name === "index.html") {
    text = text
      .replace('id="chart" aria-live="polite">', "$&" + first)
      .replace('id="latency">', "$&" + timings);
    assert.ok(text.includes(first) && text.includes(timings));
    assert.doesNotMatch(text, /<select\b/i);
  }
  text = text.replace(
    /\.\/([\w.-]+\.(?:mjs|wasm|json|css|svg|png|txt))(?=["')])/g,
    (path, file) => {
      assert.ok(
        files.includes(file),
        "Missing " + file + " referenced by " + name,
      );
      return path + "?v=" + version;
    },
  );
  writeFileSync(resolve(dir, name), text);
}
for (const [from, to] of [
  ["index.html", "style.css"],
  ["index.html", "app.mjs"],
  ["app.mjs", "charts.mjs"],
  ["app.mjs", "results.json"],
  ["worker.mjs", "oil.wasm"],
]) {
  assert.ok(read(from).includes("./" + to + "?v=" + version));
}
