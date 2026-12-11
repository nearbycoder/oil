// Include a readable first frame even on slow connections. Version every
// local import, fetch, worker and stylesheet together on each deployment.
import { readFileSync, writeFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import assert from "node:assert/strict";
import { archive, archiveLabels, archiveView } from "../site/archive.mjs";
import { samples } from "../site/samples.mjs";
import { createEngine } from "../site/engine.mjs";
import {
  escapeHTML,
  gutter,
  highlight,
  checked,
  measurement,
} from "../site/view.mjs";
import { pickerTrigger } from "../site/picker.mjs";
import { laboratory, compiler, metrics } from "../site/charts.mjs";

const dir = resolve(process.argv[2]);
const read = (name) => readFileSync(resolve(dir, name), "utf8");
const version = read("version.txt").trim().slice(0, 12);
const files = readdirSync(dir);
const study = JSON.parse(read("results.json"));
const first = laboratory(study.results, 0, false);
const archiveRows = JSON.parse(read("archive.json"));
const firstGroup = archiveView(archive(archiveRows).values().next().value);
const [sample, hint, source] = samples[0];
const invoke = await createEngine(readFileSync(resolve(dir, "oil.wasm")));
const result = invoke({ source, action: "eval" });
assert.equal(result.ok, true);
const slots = [
  ['id="example" data-label="Example">', pickerTrigger(sample)],
  ['id="metric" data-label="Metric">', pickerTrigger(metrics[0])],
  [
    'id="family" data-label="Tool family">',
    pickerTrigger(archiveLabels(archiveRows)[0]),
  ],
  ['class="gutter" aria-hidden="true">', gutter(source)],
  ['id="color">', highlight(source)],
  ['id="hint">', escapeHTML(hint)],
  ['id="status" role="status">', escapeHTML(checked(result))],
  ['id="measure">', measurement(study.environment)],
  ['id="groups" role="group" aria-label="Archived chart">', firstGroup.buttons],
  ['id="archive-chart" aria-live="polite">', firstGroup.html],
  ['id="chart" aria-live="polite">', first],
  ['id="latency">', compiler(JSON.parse(read("compiler.json")))],
];

for (const name of ["ogrep", "ofd", "odu", "ojq", "oawk"])
  assert.ok(first.includes("<span>" + name + "</span>"));
for (const name of files.filter((f) => /\.(html|mjs|css)$/.test(f))) {
  let text = read(name);
  if (name === "index.html") {
    for (const [anchor, content] of slots) {
      assert.equal(text.split(anchor).length, 2, anchor);
      assert.ok(content.length, anchor);
      text = text.replace(anchor, () => anchor + content);
    }
    text = text
      .replace(/id="source"\s*>/, () => 'id="source">' + escapeHTML(source))
      .replace(
        'id="value" aria-live="polite">Loading Oil…',
        () =>
          'id="value" class="simple" aria-live="polite">' +
          escapeHTML(result.output),
      );
    assert.ok(text.includes(escapeHTML(source) + "</textarea>"));
    assert.ok(text.includes(escapeHTML(result.output) + "</pre>"));
    assert.equal(text.match(/<button type="button" disabled>/g).length, 3);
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
