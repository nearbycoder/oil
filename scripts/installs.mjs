import { readFileSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { join } from "node:path";
import assert from "node:assert/strict";
import { escapeHTML } from "../site/view.mjs";

const root = "https://nearbycoder.github.io/oil/";
const hello = "fn main() -> unit needs { stdout } { print(42) }";

function unix(url, hash, mac) {
  return [
    "(",
    "  set -eu",
    "  mkdir oil-demo",
    "  cd oil-demo",
    `  curl -fsSL '${url}' -o oil`,
    `  echo '${hash}  oil' | ${mac ? "shasum -a 256" : "sha256sum"} -c -`,
    "  chmod +x oil",
    `  echo '${hello}' > hello.oil`,
    "  ./oil check --json hello.oil",
    "  ./oil build hello.oil -o ./hello",
    "  ./hello",
    ")",
  ].join("\n");
}

function windows(url, hash) {
  return [
    "& {",
    "  $ErrorActionPreference = 'Stop'",
    "  $null = New-Item -ItemType Directory -Path oil-demo",
    "  $oil = '.\\oil-demo\\oil.exe'",
    `  $url = '${url}'`,
    "  Invoke-WebRequest -UseBasicParsing $url -OutFile $oil",
    `  $sha = '${hash}'`,
    "  if ((Get-FileHash $oil -Algorithm SHA256).Hash -ne $sha) { throw 'SHA-256 mismatch' }",
    `  '${hello}' | Set-Content .\\oil-demo\\hello.oil -Encoding ascii`,
    "  & $oil check --json .\\oil-demo\\hello.oil",
    "  if ($LASTEXITCODE) { throw 'Check failed' }",
    "  & $oil build .\\oil-demo\\hello.oil -o .\\oil-demo\\hello.exe",
    "  if ($LASTEXITCODE) { throw 'Build failed' }",
    "  .\\oil-demo\\hello.exe",
    "}",
  ].join("\n");
}

export function installation(dir, revision) {
  assert.match(revision, /^[a-f0-9]{40}$/);
  const cargo = readFileSync(new URL("../Cargo.toml", import.meta.url), "utf8");
  const version = cargo.match(/^version = "([^"]+)"$/m)[1];
  const source = `https://github.com/nearbycoder/oil/tree/${revision}/`;
  const sums = readFileSync(join(dir, "SHA256SUMS"), "utf8").trim().split("\n");
  const platforms = [
    ["x64", "Linux x64", "oil-linux-x64", "Linux x64 · ELF", "bootstrap"],
    ["arm64", "Linux ARM64", "oil-linux-arm64", "Linux ARM64 · ELF", "bootstrap"],
    ["macos", "macOS", "oil-macos-arm64", "Apple silicon · ARM64 Mach-O", "bootstrap/targets/macos"],
    ["windows", "Windows", "oil-windows-x64.exe", "Windows x64 · PE console subset", "bootstrap/targets/windows"],
    ["reference", "Reference", null, "Rust reference compiler · Git, Cargo and Clang required", "src"],
  ];
  const tabs = [], panels = [], artifacts = [], drivers = [];
  for (const [id, label, file, target, docs] of platforms) {
    const win = id === "windows";
    let commands, links, next = "";
    if (file) {
      const binary = readFileSync(join(dir, file));
      const hash = createHash("sha256").update(binary).digest("hex");
      assert.ok(sums.includes(hash + "  " + file), file);
      const url = root + file + "?v=" + hash.slice(0, 12);
      commands = win ? windows(url, hash) : unix(url, hash, id === "macos");
      artifacts.push({
        target: file.slice("oil-".length).replace(/\.exe$/, ""),
        filename: file, url, bytes: binary.length, sha256: hash,
        documentation: source + docs,
        checkArgs: ["check", "--json", "hello.oil"],
        buildArgs: ["build", "hello.oil", "-o", win ? "hello.exe" : "./hello"],
      });
      links = `<a class="link" download href="${url}">Download compiler</a>
        <a class="link" href="./SHA256SUMS">SHA-256</a>`;
      if (!win) {
        const target = file.slice(4);
        const tool = id === "macos" ? "omac" : "odriver";
        const name = tool + "-" + target;
        const data = readFileSync(join(dir, name));
        const sha256 = createHash("sha256").update(data).digest("hex");
        assert.ok(sums.includes(sha256 + "  " + name), name);
        const href = root + name + "?v=" + sha256.slice(0, 12);
        drivers.push({ target, file: name, bytes: data.length, sha256, url: href });
        links += `<a class="link" download href="${href}">Offline project driver</a>
          <a class="link" href="${source}bootstrap/tools/${tool}">Driver guide</a>`;
        if (id === "macos") {
          links += `<a class="link" href="https://github.com/nearbycoder/oil/blob/${revision}/docs/mac-apps.md">Build a Mac app</a>`;
        }
      } else {
        links += `<a class="link" href="${source}bootstrap/targets/windows#locked-projects">Built-in project commands</a>`;
      }
      const compiler = win ? ".\\oil-demo\\oil.exe" : "./oil-demo/oil";
      next = `<p class="fine">To check your own file, save <code>main.oil</code> beside
        <code>oil-demo</code> and run <code>${compiler} check --json main.oil</code>.</p>`;
    } else {
      commands = [
        "git clone https://github.com/nearbycoder/oil.git &&",
        "cd oil &&",
        `git checkout --detach ${revision} &&`,
        "cargo build --release --locked &&",
        'out=$(mktemp -d) &&',
        "oil=./target/release/oil &&",
        '"$oil" test examples/cut.oil --json &&',
        '"$oil" build examples/cut.oil --target header -o "$out/cut.h" &&',
        '"$oil" build examples/cut.oil --target object -o "$out/cut.o" &&',
        'clang -std=c11 -I"$out" examples/cut.c "$out/cut.o" -o "$out/demo" &&',
        '"$out/demo" &&',
        '"$oil" test examples/surface.oil --json &&',
        '"$oil" build examples/surface.oil --target header -o "$out/surface.h" &&',
        '"$oil" build examples/surface.oil --target object -o "$out/surface.o" &&',
        'clang -std=c11 -I"$out" examples/surface.c "$out/surface.o" -o "$out/material" &&',
        '"$out/material" &&',
        '"$oil" test lib/camera.oil --json &&',
        '"$oil" build lib/camera.oil --target header -o "$out/camera.h" &&',
        '"$oil" build lib/camera.oil --target object -o "$out/camera.o" &&',
        'clang -std=c11 -I"$out" examples/float32.c "$out/camera.o" -o "$out/camera" &&',
        '"$out/camera"',
      ].join("\n");
      links = `<a class="link" href="./llms-reference.txt">Reference guide</a>
        <a class="link" href="https://github.com/nearbycoder/oil/blob/${revision}/docs/native-objects.md">C, C++ and Python</a>`;
      next = `<p class="fine">The first C program prints <code>132</code> frames for the
        <a class="link" href="?example=cut#playground">shot cut</a>. The second prints
        <code>24 80 143 260 1</code> for the <a class="link" href="?example=surface#playground">blue material</a>.
        Its <a class="link" href="https://github.com/nearbycoder/oil/blob/${revision}/docs/native-objects.md#return-a-material-record">generated record</a>
        holds red, green, blue, roughness in thousandths and a metallic flag.</p>
        <p class="fine">A quarter of the way through the shot,
        the <a class="link" href="?example=easing#playground">camera</a> has traveled
        <code>0.15625</code> of its path. The third program prints that position.
        The <a class="link" href="https://github.com/nearbycoder/oil/blob/${revision}/docs/native-objects.md#ease-a-camera-move">binary32 example</a>
        uses integer arithmetic in the browser. Native objects built with Clang on
        Linux x86-64 can use SSE2 for verified library operations under default
        floating-point settings.</p>
        <p class="fine">On Linux, Reference objects use separate function and data sections.
        Pass <code>-Wl,--gc-sections</code> when linking your host to discard unused sections.
        Oil accepts its own flag only for native Linux executable builds, as in
        <code>oil build app.oil -o out/app --gc-sections</code>.
        Default linking stays unchanged.</p>
        <p class="fine">To verify this build, run <code>./target/release/oil describe</code> and look for
        <code>targets.object.recordResults</code> set to <code>true</code> and
        <code>targets.object.binary32.module</code> set to <code>lib/float32.oil</code>.</p>`;
    }
    tabs.push(`<button id="${id}" aria-controls="setup-${id}" aria-pressed="${id === "x64"}">${label}</button>`);
    panels.push(`<div id="setup-${id}" role="region" aria-labelledby="${id}"${id === "x64" ? "" : " hidden"}>
      <div class="shell panel">
        <div class="prompt">
          <svg aria-hidden="true"><use href="#terminal" /></svg>${win ? "PowerShell" : "Terminal"}
          <button id="copy-${id}" aria-label="Copy ${label} commands">
            <svg aria-hidden="true"><use href="#copy" /></svg>
          </button>
        </div>
        <p class="install-target">${target}</p>
        <pre id="commands-${id}">${escapeHTML(commands)}</pre>
      </div>
      <div class="install-links">${links}
        <a class="link" href="${source}${docs}">${file ? "Build from source" : "Reference source"}</a>
      </div>${next}
    </div>`);
  }
  const manifest = { schema: "oil.install.v1", version, revision, example: hello, artifacts };
  const projects = { schema: "oil.drivers.v1", version, revision, drivers };
  writeFileSync(join(dir, "drivers.json"), JSON.stringify(projects, null, 2) + "\n");
  writeFileSync(join(dir, "install.json"), JSON.stringify(manifest, null, 2) + "\n");
  return `<div class="runs" role="group" aria-label="Installation">${tabs.join("")}</div>${panels.join("")}`;
}
