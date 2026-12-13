// Run on the staged Pages tree. Keep the compiler, host, examples and
// function index tied to the exact checkout used for this deployment.
import assert from "node:assert/strict";
import { copyFileSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { compile } from "../bootstrap/examples/wasm-compiler/host.mjs";
import { examples } from "../site/lab/examples.mjs";

const root = process.argv[2];
assert(root, "Usage: node scripts/lab.mjs PAGES_DIRECTORY");
const lab = join(root, "lab");
const read = (path) => readFileSync(path, "utf8");
const revision = read(join(root, "version.txt")).trim();
assert.match(revision, /^[0-9a-f]{40}$/);
const version = read("Cargo.toml").match(/^version = "([^"]+)"/m)[1];
const compiler = new WebAssembly.Module(readFileSync(join(lab, "compiler.wasm")));
copyFileSync("bootstrap/examples/wasm-compiler/host.mjs", join(lab, "host.mjs"));

const functions = [];
const modules = {};
function index(directory = "") {
  for (const file of readdirSync("bootstrap/lib/" + directory, { withFileTypes: true })) {
    const path = directory + file.name;
    if (file.isDirectory() && !["tests", "examples"].includes(file.name))
      index(path + "/");
    if (!file.isFile() || !path.endsWith(".oil") || /^(?:test_|tests\.)/.test(file.name))
      continue;
    const source = read("bootstrap/lib/" + path);
    if (/^(?:export )?fn main\(/m.test(source)) continue;
    const group = directory ? path.split("/")[0] : "helpers";
    const lesson = examples.find(item => item.files?.includes(path));
    if (lesson) modules[path] = source;

    // Public declarations can span lines, have callback parameters and
    // end with an effect set. Leave private and internal helpers out.
    const starts = /^(?:export )?fn ([a-zA-Z]\w*)\b/gm;
    for (const { index, 1: name } of source.matchAll(starts)) {
      const end = source.indexOf("{", index);
      const body = /\bneeds\s*$/.test(source.slice(index, end))
        ? source.indexOf("{", end + 1) : end;
      const signature = source.slice(index, body).replace(/\s+/g, " ").trim();
      assert(body > index && signature.includes("->") && signature.length < 1000, path + " " + name);
      const line = source.slice(0, index).split("\n").length;
      functions.push({ group, path, name, signature, line, example: lesson?.id });
    }
  }
}
index();
for (const { files = [] } of examples)
  for (const path of files) assert(modules[path], "Missing library module " + path);

// Check the actual call with the staged Wasm compiler. A new Linux
// builtin can lack a fixture, in which case it stays reference-only.
const { fixtures } = JSON.parse(read("bootstrap/agent/capabilities/matrix.json"));
const { builtins } = JSON.parse(read("bootstrap/agent/builtins.json"));
for (const { name, args, returns, needs } of builtins) {
  const call = "builtin." + name;
  const probe = fixtures[call] ?? fixtures[call + "." + args[0]];
  let wasm = false;
  if (probe) {
    try {
      compile(compiler, Buffer.from(probe.source));
      wasm = true;
    } catch (error) {
      if (!(error instanceof SyntaxError)) throw error;
    }
  }
  const effects = needs.length ? " needs { " + needs.join(", ") + " }" : "";
  const signature = name + "(" + args.join(", ") + ") -> " + returns + effects;
  functions.push({ name, signature, group: "builtins", wasm });
}

functions.sort((a, b) => Number(Boolean(b.example)) - Number(Boolean(a.example))
  || a.name.localeCompare(b.name, "en") || a.signature.localeCompare(b.signature, "en"));
writeFileSync(join(lab, "library.json"), JSON.stringify(functions));
writeFileSync(join(lab, "modules.json"), JSON.stringify(modules));
for (const file of ["index.html", "app.mjs", "worker.mjs", "lab.mjs"]) {
  const path = join(lab, file);
  const contents = read(path)
    .replaceAll("OIL_REVISION", revision)
    .replaceAll("OIL_VERSION", version)
    .replace(/\.\.?\/[\w.-]+\.(?:mjs|css|json|wasm|svg|woff2)(?=["')])/g,
      asset => asset + "?v=" + revision.slice(0, 12));
  writeFileSync(path, contents);
}
