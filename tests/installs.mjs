// Exercise the commands people actually copy from the staged HTML, offline.
import { strict as assert } from "node:assert";
import { createHash } from "node:crypto";
import { readFileSync, mkdtempSync, rmSync, existsSync } from "node:fs";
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
assert.match(read("AGENTS.md"), /https:\/\/github.com\/nearbycoder\/oil\/blob\/[a-f0-9]{40}\/docs\/platform-bootstrap.md/);
assert.ok(site.includes('href="./AGENTS.md?v='));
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
  assert.ok(site.includes(`download href="${url}"`));
  assert.match(script, /print\(42\)/);
  if (id === "windows") {
    assert.ok(script.indexOf("Get-FileHash") < script.indexOf("& $oil check"));
    assert.doesNotMatch(script, /--json/);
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
    assert.match(good.stdout, /\n42\n$/);
    assert.notEqual(run(script).status, 0, "existing installation must not be replaced");
    const bad = run(script.replace(hash, "0".repeat(64)).replaceAll("oil-demo", "tampered"));
    assert.notEqual(bad.status, 0);
    assert.ok(!existsSync(join(work, "tampered", "hello.oil")));
  } finally {
    rmSync(work, {recursive: true, force: true});
  }
}
console.log("Verified installation panels, four downloads, host example and checksum refusal");
