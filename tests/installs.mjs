// Exercise the commands people actually copy from the staged HTML, offline.
import { strict as assert } from "node:assert";
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync, mkdtempSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { spawnSync } from "node:child_process";

const dir = resolve(process.argv[2]);
const read = (path) => readFileSync(join(dir, path), "utf8");
const site = read("index.html");
const commands = (id) => {
  const panel = site.split(`id="setup-${id}"`)[1].split("</pre>")[0];
  assert.ok(panel.includes(`id="copy-${id}"`));
  assert.ok(site.includes(`aria-controls="setup-${id}" aria-pressed="${id === "x64"}"`));
  return panel.split(`<pre id="commands-${id}">`)[1]
    .replaceAll("&gt;", ">").replaceAll("&lt;", "<").replaceAll("&amp;", "&");
};
assert.match(commands("reference"), /cargo build --release --locked/);
assert.equal(spawnSync("sh", ["-n"], {input: commands("reference")}).status, 0);
assert.ok(commands("reference").includes('--target object -o "$out/cut.o"'));
assert.ok(commands("reference").includes('--target header -o "$out/cut.h"'));
assert.ok(commands("reference").includes('examples/cut.c "$out/cut.o"'));
for (const line of [
  'test examples/surface.oil --json',
  'build examples/surface.oil --target header -o "$out/surface.h"',
  'build examples/surface.oil --target object -o "$out/surface.o"',
  'clang -std=c11 -I"$out" examples/surface.c "$out/surface.o" -o "$out/material"',
  '"$out/material" &&',
  'test lib/camera.oil --json',
  'build lib/camera.oil --target header -o "$out/camera.h"',
  'build lib/camera.oil --target object -o "$out/camera.o"',
  'clang -std=c11 -I"$out" examples/float32.c "$out/camera.o" -o "$out/camera"',
  '"$out/camera"',
]) assert.ok(commands("reference").includes(line), line);
assert.ok(site.includes("24 80 143 260 1"));
assert.ok(site.includes("targets.object.recordResults"));
assert.ok(site.includes("0.15625"));
assert.ok(site.includes("targets.object.binary32.module"));
const [downloadPanels, referencePanel] = site.split('id="setup-reference"');
assert.doesNotMatch(downloadPanels, /--gc-sections/);
assert.doesNotMatch(commands("reference"), /--gc-sections/);
assert.ok(referencePanel.includes("On Linux, Reference objects use separate function and data sections."));
assert.ok(referencePanel.includes("<code>-Wl,--gc-sections</code>"));
assert.ok(referencePanel.includes("<code>oil build app.oil -o out/app --gc-sections</code>"));
assert.equal(read("float32.oil"), readFileSync(new URL("../lib/float32.oil", import.meta.url), "utf8"));
assert.ok(site.includes('href="?example=easing#playground"'));
assert.ok(site.includes('href="?example=surface#playground"'));
assert.ok(site.includes('href="?example=cut#playground"'));
assert.ok(site.includes('href="?example=camera#playground"'));
assert.ok(site.includes('href="?platform=reference#start"'));
assert.match(read("AGENTS.md"), /https:\/\/github.com\/nearbycoder\/oil\/blob\/[a-f0-9]{40}\/docs\/platform-bootstrap.md/);
for (const [, link] of read("AGENTS.md").matchAll(/\]\(([^)]+)\)/g)) {
  if (["llms.txt", "llms-reference.txt"].includes(link)) {
    assert.ok(read(link).length);
    continue;
  }
  assert.ok(link.startsWith("https://nearbycoder.github.io/oil/") ||
    link.startsWith(`https://github.com/nearbycoder/oil/blob/${read("version.txt").trim()}/`), link);
}
assert.ok(site.includes('href="./AGENTS.md?v='));
const manifest = JSON.parse(read("install.json"));
assert.equal(manifest.schema, "oil.install.v1");
const cargo = readFileSync(new URL("../Cargo.toml", import.meta.url), "utf8");
assert.equal(manifest.version, cargo.match(/^version = "([^"]+)"$/m)[1]);
assert.ok(site.includes(`Oil v${manifest.version}`));
const notes = `docs/releases/v${manifest.version}.md`;
const pinnedNotes = `https://github.com/nearbycoder/oil/blob/${manifest.revision}/${notes}`;
assert.ok(site.includes(pinnedNotes));
assert.ok(read("AGENTS.md").includes(pinnedNotes));
assert.ok(read("AGENTS.md").includes(
  `/blob/${manifest.revision}/bootstrap/targets/windows/README.md#locked-projects)`));
assert.ok(existsSync(new URL("../" + notes, import.meta.url)));
assert.doesNotMatch(site, /github\.com\/nearbycoder\/oil\/(?:blob|tree)\/main\//);
for (const profile of ["llms.txt", "llms-reference.txt"])
  assert.ok(read(profile).startsWith(`Oil ${manifest.version} | `), profile);
const editor = JSON.parse(readFileSync(new URL("../editors/vscode/package.json", import.meta.url), "utf8"));
assert.equal(editor.version, manifest.version);
assert.ok(commands("reference").includes(`git checkout --detach ${manifest.revision}`));
assert.ok(site.includes(`href="https://github.com/nearbycoder/oil/blob/${manifest.revision}/docs/native-objects.md"`));
assert.ok(site.includes(`href="https://github.com/nearbycoder/oil/blob/${manifest.revision}/docs/native-objects.md#return-a-material-record"`));
assert.ok(site.includes(`href="https://github.com/nearbycoder/oil/blob/${manifest.revision}/docs/native-objects.md#ease-a-camera-move"`));
for (const asset of [site, read("worker.mjs")])
  assert.ok(asset.includes(`"./float32.oil?v=${manifest.revision.slice(0, 12)}"`));
assert.equal(manifest.revision, read("version.txt").trim());
assert.ok(site.includes(`href="./install.json?v=${manifest.revision.slice(0, 12)}"`));
assert.equal(manifest.artifacts.length, 4);
assert.ok(site.includes(`src="./relay.png?v=${manifest.revision.slice(0, 12)}"`));
if (existsSync(join(dir, "relay"))) {
  const app = JSON.parse(read("relay/manifest.json"));
  assert.equal(app.schema, "oil.relay.v1");
  assert.equal(app.revision, manifest.revision);
  assert.equal(app.version, manifest.version);
  assert.equal(app.crudeRevision, readFileSync(new URL("../bootstrap/examples/relay/desktop/crude.rev", import.meta.url), "utf8").trim());
  assert.deepEqual(app.flags, ["--checked"]);
  assert.deepEqual(app.downloads.map(d => d.target).sort(), ["linux-arm64", "linux-x64"]);
  const sums = [];
  for (const d of app.downloads) {
    assert.equal(d.file, `relay-${d.target}.tar.gz`);
    const archive = readFileSync(join(dir, "relay", d.file));
    assert.equal(d.bytes, archive.length);
    assert.equal(d.sha256, createHash("sha256").update(archive).digest("hex"));
    assert.ok(site.includes(`href="./relay/${d.file}?v=${app.revision.slice(0, 12)}"`));
    sums.push(`${d.sha256}  ${d.file}`);
  }
  assert.deepEqual(read("relay/SHA256SUMS").trim().split("\n").sort(), sums.sort());
  assert.ok(site.includes(`href="./relay/SHA256SUMS?v=${app.revision.slice(0, 12)}"`));
  assert.ok(site.includes(`/blob/${app.revision}/bootstrap/examples/relay/START.md`));
} else {
  assert.ok(!site.includes('href="./relay/'));
}
const projects = JSON.parse(read("drivers.json"));
assert.equal(projects.schema, "oil.drivers.v1");
assert.equal(projects.version, manifest.version);
assert.equal(projects.revision, manifest.revision);
assert.deepEqual(projects.drivers.map(d => d.target), ["linux-x64", "linux-arm64", "macos-arm64"]);
// Both development and release notes pin the seven staged artifacts.
// Compare the whole list so a removed or duplicate entry also fails.
const downloads = [...manifest.artifacts, ...projects.drivers].map(item => ({
  file: item.filename ?? item.file, bytes: item.bytes, sha256: item.sha256,
}));
assert.deepEqual(read("SHA256SUMS").trim().split("\n").sort(),
  downloads.map(d => `${d.sha256}  ${d.file}`).sort());
{
  const release = readFileSync(new URL("../" + notes, import.meta.url), "utf8");
  const rows = [...release.matchAll(/^\| [^|]+ \| `([\w.-]+)` \| (\d+) \| `([a-f0-9]{64})` \|$/gm)];
  const files = rows.map(([, file, size, sha256]) => ({file, bytes: Number(size), sha256}));
  const byFile = (a, b) => a.file.localeCompare(b.file);
  assert.deepEqual(files.sort(byFile), downloads.sort(byFile), "documented hashes and sizes");
}
assert.ok(site.includes(`href="https://github.com/nearbycoder/oil/blob/${manifest.revision}/docs/mac-apps.md"`));
for (const driver of projects.drivers) {
  const tool = driver.target === "macos-arm64" ? "omac" : "odriver";
  assert.equal(driver.file, tool + "-" + driver.target);
  assert.ok(site.includes(`href="https://github.com/nearbycoder/oil/tree/${manifest.revision}/bootstrap/tools/${tool}"`));
  const bytes = readFileSync(join(dir, driver.file));
  const hash = createHash("sha256").update(bytes).digest("hex");
  assert.equal(driver.sha256, hash);
  assert.equal(driver.bytes, bytes.length);
  assert.ok(read("SHA256SUMS").includes(hash + "  " + driver.file));
  assert.equal(driver.url, "https://nearbycoder.github.io/oil/" + driver.file + "?v=" + hash.slice(0, 12));
  assert.ok(site.includes(`href="${driver.url}"`));
  if (tool === "omac") {
    const guide = readFileSync(new URL("../docs/mac-apps.md", import.meta.url), "utf8");
    assert.ok(guide.includes(`curl -fsSL '${driver.url}' -o oil-tools/omac`));
    assert.ok(guide.includes(`'${hash}  oil-tools/omac' | shasum -a 256 -c -`));
    assert.ok(guide.includes(`git clone --branch v${manifest.version} https://github.com/nearbycoder/oil.git`));
  }
}
assert.equal(manifest.example, "fn main() -> unit needs { stdout } { print(42) }");
for (const [id, file] of Object.entries({
  x64: "oil-linux-x64", arm64: "oil-linux-arm64",
  macos: "oil-macos-arm64", windows: "oil-windows-x64.exe",
})) {
  const script = commands(id);
  const binary = join(dir, file);
  const hash = createHash("sha256").update(readFileSync(binary)).digest("hex");
  const url = "https://nearbycoder.github.io/oil/" + file + "?v=" + hash.slice(0, 12);
  assert.ok(read("SHA256SUMS").includes(hash + "  " + file));
  assert.ok(script.includes(hash) && script.includes(url));
  const artifact = manifest.artifacts.find((row) => row.filename === file);
  assert.equal(artifact.target, {x64: "linux-x64", arm64: "linux-arm64", macos: "macos-arm64", windows: "windows-x64"}[id]);
  assert.equal(artifact.url, url);
  assert.equal(artifact.bytes, readFileSync(binary).length);
  assert.equal(artifact.sha256, hash);
  assert.ok(artifact.documentation.startsWith("https://github.com/nearbycoder/oil/tree/" + manifest.revision + "/bootstrap"));
  assert.deepEqual(artifact.checkArgs, ["check", "--json", "hello.oil"]);
  assert.deepEqual(artifact.buildArgs, ["build", "hello.oil", "-o", id === "windows" ? "hello.exe" : "./hello"]);
  assert.ok(site.includes(`download href="${url}"`));
  assert.match(script, /print\(42\)/);
  const panel = site.split(`id="setup-${id}"`)[1].split('<div id="setup-')[0];
  const checkFile = (id === "windows" ? ".\\oil-demo\\oil.exe" : "./oil-demo/oil") + " check --json main.oil";
  assert.ok(panel.includes(`<code>${checkFile}</code>`));
  if (id === "windows") {
    const verify = script.indexOf("Get-FileHash $oil -Algorithm SHA256");
    assert.ok(verify >= 0 && verify < script.indexOf("& $oil check"));
    assert.ok(script.includes("throw 'SHA-256 mismatch'"));
    assert.match(script, /& \$oil check --json /);
    assert.doesNotMatch(script, /--(?:detail|all|must-use|strict-borrows)/);
    assert.match(script, /-Encoding ascii/);
    continue;
  }
  assert.equal(spawnSync("sh", ["-n"], {input: script}).status, 0);
  if (id !== process.arch) continue;
  const work = mkdtempSync(join(tmpdir(), "oil install "));
  try {
    const run = (source) => spawnSync("sh", {
      cwd: work, encoding: "utf8", input: source.replace(`curl -fsSL '${url}' -o oil`, 'cp "$BINARY" oil'),
      env: {...process.env, BINARY: binary},
    });
    const good = run(script);
    assert.equal(good.status, 0, good.stderr);
    assert.equal(JSON.parse(good.stdout.split("\n")[1]).ok, true);
    assert.match(good.stdout, /\n42\n$/);
    // Follow the published guide with only the verified download on disk.
    const guide = read("AGENTS.md").split("```sh\n")[1].split("```")[0];
    const next = run(guide);
    assert.equal(next.status, 0, next.stderr);
    const [check, ...output] = next.stdout.trimEnd().split("\n");
    assert.equal(JSON.parse(check).ok, true);
    assert.deepEqual(output, ["42"]);
    const compiler = join(work, "oil-demo", "oil");
    writeFileSync(join(work, "main.oil"), manifest.example + "\n");
    const fileCheck = run(checkFile);
    assert.equal(fileCheck.status, 0, fileCheck.stderr);
    assert.equal(JSON.parse(fileCheck.stdout).ok, true);
    writeFileSync(join(work, "hello.oil"), manifest.example + "\n");
    const invoke = args => spawnSync(compiler, args, {cwd: work, encoding: "utf8"});
    const checked = invoke(artifact.checkArgs);
    assert.equal(checked.status, 0);
    const report = JSON.parse(checked.stdout);
    assert.equal(report.ok, true);
    assert.equal(invoke(artifact.buildArgs).status, 0);
    const exe = join(work, "hello");
    const contents = readFileSync(exe);
    assert.equal(contents.length, report.imageBytes);
    const example = spawnSync(exe, [], {cwd: work, encoding: "utf8"});
    assert.equal(example.status, 0);
    assert.equal(example.stdout, "42\n");
    assert.notEqual(invoke(artifact.buildArgs).status, 0, "do not overwrite an existing build");
    assert.deepEqual(readFileSync(exe), contents);
    assert.notEqual(run(script).status, 0, "existing installation must not be replaced");
    const bad = run(script.replace(hash, "0".repeat(64)).replaceAll("oil-demo", "tampered"));
    assert.notEqual(bad.status, 0);
    assert.ok(!existsSync(join(work, "tampered", "hello.oil")));
  } finally {
    rmSync(work, {recursive: true, force: true});
  }
}
console.log("Verified installation panels, four compilers, three project drivers, host example and checksum refusal");
