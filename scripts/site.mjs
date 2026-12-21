// Include a readable first frame even on slow connections. Version every
// local import, fetch, worker and stylesheet together on each deployment.
import { readFileSync, writeFileSync, readdirSync, copyFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { resolve } from "node:path";
import assert from "node:assert/strict";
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
import { applePlots } from "./apple.mjs";
import { arrayPlots } from "./array-reads.mjs";
import { commandInputs } from "./inputs.mjs";
import { installation } from "./installs.mjs";
import { inputPlots } from "../site/inputs.mjs";
import { raceHTML } from "../site/race.mjs";
import { suites } from "../site/studies.mjs";
import { signedPlots } from "../site/signed.mjs";
import {
  laboratory,
  compiler,
  selfhost,
  applicationBuilds,
  commandBuilds,
  commandSuite,
  checkSessions,
  compilerCosts,
  readerCosts,
  bodyReuse,
  compilerScaling,
  integratedBuilds,
  series,
  metrics,
  compatibility,
  standaloneChecks,
  highlights,
} from "../site/charts.mjs";

const dir = resolve(process.argv[2]);
const read = (name) => readFileSync(resolve(dir, name), "utf8");
const revision = read("version.txt").trim();
const version = revision.slice(0, 12);
// Relative repository links in the agent guide must also work from Pages.
const guide = read("AGENTS.md").replace(/\]\(((?:bench|bootstrap|docs|site)\/[\w./-]+)(#[\w-]+)?\)/g, (_, path, anchor = "") => {
  readFileSync(resolve(path));
  return `](https://github.com/nearbycoder/oil/blob/${revision}/${path}${anchor})`;
});
writeFileSync(resolve(dir, "AGENTS.md"), guide);
const inputs = commandInputs();
inputPlots(inputs); // Validate all optional charts before publishing the compact data.
writeFileSync(resolve(dir, "command-inputs.json"), JSON.stringify(inputs));
const install = installation(dir, revision);
copyFileSync(new URL("../lib/float32.oil", import.meta.url), resolve(dir, "float32.oil"));
const files = readdirSync(dir);
const archive = suites[0];
assert.equal(archive.id, "pure");
const study = JSON.parse(read(archive.file));
const first = laboratory(study.results, 0, false);
const [sample, hint, source] = samples[0];
const invoke = await createEngine(readFileSync(resolve(dir, "oil.wasm")));
const result = invoke({ source, action: "eval" });
assert.equal(result.ok, true);
const checks = JSON.parse(read("conformance.json"));
const summary = compatibility(checks);
const standalone = standaloneChecks(JSON.parse(read("standalone-x64.json")), checks);
const emulated = standaloneChecks(JSON.parse(read("standalone-arm64.json")), checks);
assert.deepEqual(standalone, emulated, "Give divergent target results their own display");
const timings = JSON.parse(read("compiler.json"));
const scaling = JSON.parse(read("language.json"));
const order = JSON.parse(read("order.json"));
const latest = integratedBuilds(JSON.parse(read("integrated.json")), order);
function compileStudy(source, apps) {
  const study = JSON.parse(read(source));
  const projects = JSON.parse(read(apps));
  const plots = integratedBuilds(study, order, projects);
  const compilers = {
    before: { sha256: study.sha256.before },
    after: { sha256: study.sha256.after },
  };
  return { ...plots, applications: applicationBuilds(projects, { compilers }), projects, study };
}
const parser = compileStudy("parser.json", "parser-apps.json");
const updates = compileStudy("updates-compiler.json", "updates-applications.json");
const firstCommands = JSON.parse(read("updates-commands.json"));
const followup = JSON.parse(read("command-followup.json"));
const commands = commandBuilds(firstCommands, updates.projects);
const repeat = commandBuilds(followup, updates.projects, firstCommands);
const sessions = JSON.parse(read("check-sessions.json"));
const edits = checkSessions(sessions, followup);
// The captions quote pinned runs. Review them with any dataset change.
function pinnedReport(file, sha256) {
  const data = read(file);
  assert.equal(createHash("sha256").update(data).digest("hex"), sha256,
    "Review benchmark captions for changed " + file);
  return JSON.parse(data);
}
const apple = applePlots(
  pinnedReport("apple-first.json", "b23299712df5df249e9eb57e65a197e076ee47b9aa4e658b53350f47ba50e7a8"),
  pinnedReport("apple-repeat.json", "568ca8587a0ebf94b41dd015300b7bdbb9c2382fdd609a3773db2f82b004d171"),
);
const updatedApple = applePlots(
  pinnedReport("apple-updated.json", "a91a4c71ecc11d7cc32e20306a89ff5671a18f5e1d1a9339e961080dbce8c569"),
  pinnedReport("apple-updated-repeat.json", "9c3fd2821ad2d985f09908ab8dfffe0eab98a682dea45e93353bf5a9d34d7a01"),
);
const countsApple = applePlots(
  pinnedReport("apple-counts.json", "24a113534a60804f885273864dffe4f1697e64a868d9ad02866d6f0da8711cb7"),
  pinnedReport("apple-counts-repeat.json", "4b8777bb3352e71ca7b00a2220462d2f28078617459bbb7b4094a521d1257be3"),
);
const descriptorsApple = applePlots(
  pinnedReport("apple-descriptors.json", "826b140fd2441564fcf4d2420afdd6379d36ff272e4b5602cfe28a4007dca71c"),
  pinnedReport("apple-descriptors-repeat.json", "9b4fc86e83793854233b42dec962a8468466026b05b80ebc5af8c0e49f402c6f"),
);
const matched = commandBuilds(
  pinnedReport("commands-8d822e8.json", "d614f9703eae32279359fd47e86a03954b16cff2ffb7cc827ee9c5cf53e9c575"),
  updates.projects, followup, JSON.parse(read("freestanding-arrays-3.json")),
);
pinnedReport("freestanding-spans-1.json", "e2436b0739ce4334ce291aa52c9e1daac2962331b0515f81931f6955d348abcc");
pinnedReport("freestanding.json", "a8f70b6332b1a2ba233b502783e99538b3e7d030d0eb8428a0f633d878f6f556");
const costs = compilerCosts(
  pinnedReport("compiler-cost.json", "73770c7bbe213f09c50c86273b4587566c25ec5a962e5af81edbac41cae6632a"),
  pinnedReport("compiler-batch.json", "4074d4fb5b3acc6c99d9b56c77efb504b4628921cd0e0e0651a4483848e5952c"),
  sessions,
  updates.study,
);
const builds = pinnedReport("const-cost.json", "bfdb6ecc873fe4760a1d80fc187a40bc4051b271749d46d23ac2fc0172657312");
const reader = readerCosts(builds);
// Verify all the lazy views before publishing a page that links to them.
const review = signedPlots(JSON.parse(read("signed-cost.json")));
const page = read("index.html");
for (const [group, views] of Object.entries(review)) {
  assert.ok(page.includes('id="review-' + group + '-intro"'));
  assert.ok(page.includes('id="review-' + group.replace(/^(records|first)-/, "") + '"'));
  for (const [id, markup] of Object.entries(views)) {
    assert.ok(page.includes('id="review-' + id + '"'));
    for (const row of markup.split('<div class="line">').slice(1))
      assert.ok(row.includes('class="bar oil"'));
  }
}
const reuse = bodyReuse(
  pinnedReport("body-reuse.json", "69bc74f705125a7804a9d4224328a2b6dbd65b1d0862eb2e07199fcf7ed71a92"),
  builds,
);
const race = raceHTML(
  JSON.parse(read("levenshtein.json")),
  JSON.parse(read("levenshtein-kernel.json")),
);
const relay = files.includes("relay");
const setup = relay ? "blob/main/bootstrap/examples/relay/START.md" : "tree/main/bootstrap/examples/relay#run-it-locally";
const slots = [
  ["<!-- relay setup -->", `<a class="button gold" href="https://github.com/nearbycoder/oil/${setup}">Set up Relay <svg aria-hidden="true"><use href="#out" /></svg></a>`],
  ["<!-- relay downloads -->", relay ? `<p>Get the server, web app and desktop client together.
    The desktop needs X11 or Xwayland.</p>
    <div class="jump">
      <a class="link" href="./relay/relay-linux-x64.tar.gz?v=${version}" download>Linux x64 ↓</a>
      <a class="link" href="./relay/relay-linux-arm64.tar.gz?v=${version}" download>Linux ARM64 ↓</a>
      <a class="link" href="./relay/SHA256SUMS?v=${version}">Checksums</a>
    </div>` : "<p>Build the Linux apps locally with Oil and Crude.</p>"],
  ["<!-- checked reads -->", arrayPlots(
    pinnedReport("array-reads.json", "a227e6bae0eedd069c5d7dfe100197a0600aae6ff2996a86c333a7ad9f1c859d"),
    pinnedReport("array-repeat.json", "674b84a182aed939b7432f17937f55f6e033df51809ac718bbe89b405856acd9"),
  )],
  ["<!-- installation -->", install],
  ["<!-- Levenshtein race -->", race],
  ["<!-- graph art -->", read("stream.svg")],
  ["<!-- measurements -->", highlights(study.results, standalone, timings, matched)],
  ['id="checks" aria-live="polite">', standalone.html],
  ['id="hosted-results">', summary.html],
  ['id="scope" role="status">', escapeHTML(archive.scope)],
  ['id="suite" data-label="Benchmark suite">', pickerTrigger(commandSuite)],
  ['id="example" data-label="Example">', pickerTrigger(sample)],
  ['id="metric" data-label="Metric">', pickerTrigger(metrics[0])],
  ['class="gutter" aria-hidden="true">', gutter(source)],
  ['id="color">', highlight(source)],
  ['id="hint">', escapeHTML(hint)],
  ['id="status" role="status">', escapeHTML(checked(result))],
  ['id="measure">', measurement(study.environment)],
  ['id="chart" aria-live="polite">', first],
  ['id="latency">', compiler(timings)],
  ["<!-- caller builds -->", compilerScaling(JSON.parse(read("callers.json")))],
  ["<!-- declaration order -->", compilerScaling(order, true)],
  ["<!-- parser callees -->", parser.callees],
  ["<!-- parser callers -->", parser.callers],
  ["<!-- parser applications -->", parser.applications],
  ["<!-- updates callees -->", updates.callees],
  ["<!-- updates callers -->", updates.callers],
  ["<!-- updates applications -->", updates.applications],
  ["<!-- apple first -->", apple.first],
  ["<!-- apple repeat -->", apple.repeat],
  ["<!-- apple updated -->", updatedApple.first],
  ["<!-- apple updated repeat -->", updatedApple.repeat],
  ["<!-- apple counts -->", countsApple.first],
  ["<!-- apple counts repeat -->", countsApple.repeat],
  ["<!-- apple descriptors -->", descriptorsApple.first],
  ["<!-- apple descriptors repeat -->", descriptorsApple.repeat],
  ["<!-- latest peers -->", matched.peers],
  ["<!-- latest changes -->", matched.changes],
  ["<!-- followup peers -->", repeat.peers],
  ["<!-- followup changes -->", repeat.changes],
  ...Object.entries(edits).map(([stage, html]) => ["<!-- edit " + stage + " -->", html]),
  ...Object.entries(reuse).map(([stage, html]) => ["<!-- reuse " + stage + " -->", html]),
  ...Object.entries(reader).map(([id, html]) => ["<!-- reader " + id + " -->", html]),
  ["<!-- updates peers -->", commands.peers],
  ["<!-- updates changes -->", commands.changes],
  ...Object.entries(costs).map(([id, html]) => ["<!-- cost " + id + " -->", html]),
  ["<!-- latest callees -->", latest.callees],
  ["<!-- latest callers -->", latest.callers],
  ["<!-- compiler scaling -->", compilerScaling(scaling)],
  ["<!-- application builds -->", applicationBuilds(JSON.parse(read("applications.json")), scaling)],
  ["<!-- busy builds -->", applicationBuilds(JSON.parse(read("applications-busy.json")), scaling)],
  ["<!-- self-hosted compiler -->", selfhost(JSON.parse(read("selfhost.json")))],
  ["<!-- paired rounds -->", series(JSON.parse(read("series.json")))],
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
      .replace(/(https:\/\/github\.com\/nearbycoder\/oil\/(?:blob|tree)\/)main\//g, `$1${revision}/`)
      .replace("__TOOL_SOURCE__", "https://github.com/nearbycoder/oil/tree/" + archive.source)
      .replace("__TOOL_DATA__", archive.file)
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
    for (const row of text.split('<div class="line').slice(1))
      assert.ok(row.includes('class="bar oil"'));
    assert.doesNotMatch(text, /<(?:select|meter)\b/i);
  }
  text = text.replace(
    /\.\/([\w.-]+\.(?:mjs|wasm|oil|json|css|svg|webp|png|txt|md|woff2))(?=["')])/g,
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
  ["index.html", "install.json"],
  ["index.html", "graphs.css"],
  ["index.html", "apple.css"],
  ["index.html", "array-reads.json"],
  ["index.html", "array-repeat.json"],
  ["index.html", "apple-first.json"],
  ["index.html", "apple-repeat.json"],
  ["index.html", "apple-updated.json"],
  ["index.html", "apple-updated-repeat.json"],
  ["index.html", "apple-counts.json"],
  ["index.html", "apple-counts-repeat.json"],
  ["index.html", "apple-descriptors.json"],
  ["index.html", "apple-descriptors-repeat.json"],
  ["index.html", "race.css"],
  ["index.html", "levenshtein.json"],
  ["index.html", "levenshtein-kernel.json"],
  ["index.html", "selfhost.json"],
  ["index.html", "parser.json"],
  ["index.html", "parser-apps.json"],
  ["index.html", "updates-compiler.json"],
  ["index.html", "updates-applications.json"],
  ["index.html", "updates-commands.json"],
  ["index.html", "command-followup.json"],
  ["index.html", "commands-8d822e8.json"],
  ["index.html", "check-sessions.json"],
  ["index.html", "compiler-cost.json"],
  ["index.html", "compiler-batch.json"],
  ["index.html", "const-cost.json"],
  ["index.html", "body-reuse.json"],
  ["app.mjs", "signed-cost.json"],
  ["app.mjs", "signed.mjs"],
  ["signed.mjs", "charts.mjs"],
  ["index.html", "applications.json"],
  ["index.html", "applications-busy.json"],
  ["index.html", "language.json"],
  ["index.html", "integrated.json"],
  ["index.html", "order.json"],
  ["index.html", "callers.json"],
  ["index.html", "series.json"],
  ["app.mjs", "command-inputs.json"],
  ["app.mjs", "inputs.mjs"],
  ["inputs.mjs", "charts.mjs"],
  ["app.mjs", "replay.mjs"],
  ["replay.mjs", "race.mjs"],
  ["index.html", "app.mjs"],
  ["app.mjs", "charts.mjs"],
  ["app.mjs", "studies.mjs"],
  ["app.mjs", "requests.mjs"],
  ["app.mjs", "cut.mjs"],
  ["app.mjs", "surface.mjs"],
  ["surface.mjs", "samples.mjs"],
  ["app.mjs", "easing.mjs"],
  ["easing.mjs", "samples.mjs"],
  ["worker.mjs", "float32.mjs"],
  ["worker.mjs", "float32.oil"],
  ["index.html", "float32.oil"],
  ...suites.map(({ file }) => ["studies.mjs", file.slice(2)]),
  ["index.html", "droplet.webp"],
  ["index.html", "relay.png"],
  ["style.css", "dm-sans.woff2"],
  ["style.css", "instrument-serif.woff2"],
  ["style.css", "geist-mono.woff2"],
  ["style.css", "current.webp"],
  ["worker.mjs", "oil.wasm"],
]) {
  assert.ok(read(from).includes("./" + to + "?v=" + version));
}
