// Integration test only. Load the separate Crude checkout without modifying it.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const [root, seed, tmp, host, ...guest] = process.argv.slice(2);
function manifest(name, optional = false) {
  const path = join(root, "examples", name + ".txt");
  if (optional && !existsSync(path)) return [];
  const entries = readFileSync(path, "utf8").match(/\S+/g) ?? [];
  assert.equal(new Set(entries).size, entries.length, "Duplicate scene in " + name);
  return entries;
}
const scenes = manifest("scenes");
assert(scenes.length > 0);
const highres = new Set(manifest("highres", true));
for (const scene of highres)
  assert(scenes.includes(scene), "Unknown high-resolution scene " + scene);

function run([program, ...args]) {
  const result = spawnSync(program, args, {
    timeout: 30000,
    maxBuffer: 8 * 1024 * 1024,
  });
  if (result.error) throw result.error;
  assert.equal(result.status, 0, result.stderr.toString() || result.signal);
  assert.equal(result.stderr.length, 0);
  return result.stdout;
}

function sources(scene) {
  const lib = ["surface", "text", "png", "ui", "widgets", "list", "slider"];
  if (["grapheme", "richtext", "diffview"].includes(scene)) lib.push("utf8");
  if (["grapheme", "richtext"].includes(scene)) lib.push("grapheme_data");
  if (scene === "richtext") lib.push("grapheme");
  if (["sidebar", "numberfield"].includes(scene)) lib.push("editor");
  if (highres.has(scene)) lib.push("hd_font", "hd");
  const files = lib.map((name) => join(root, "src", name + ".oil"));
  if (["precision", "rangepair"].includes(scene))
    files.push("../../lib/fixed/fixed.oil", "../../lib/fixed/decimal.oil");
  return [
    ...files,
    join(root, "src", scene + ".oil"),
    join(root, "examples", scene + ".oil"),
  ];
}

// Native uses ordinary calls with literals. Wasm receives each event through
// exported memory, so event data never needs to be compiled into the module.
function replay(scene) {
  const input = readFileSync(join(root, "tests", scene + ".replay"), "utf8")
    .match(/\S+/g) ?? [];
  const steps = [];
  const messages = [];
  function position() {
    const n = input.shift();
    assert.match(n, /^\d+$/);
    assert(BigInt(n) <= 0xffffffffffffffffn);
    return n;
  }
  while (input.length) {
    const key = input.shift();
    let event;
    if (key === "tap") {
      const x = position();
      const y = position();
      messages.push([2n, BigInt(x), BigInt(y)]);
      event = `tap(${x},${y},true)`;
    } else if (key === "at") {
      const time = position();
      messages.push([3n, BigInt(time)]);
      event = `tick(${time})`;
    } else {
      const bytes = new TextEncoder().encode(key);
      assert(bytes.length <= 256 && !bytes.includes(0));
      messages.push([4n, BigInt(bytes.length), ...Array.from(bytes, BigInt)]);
      event = "key(" + JSON.stringify(key) + ",true)";
    }
    steps.push("let e" + steps.length + "=" + scene + "_scene_" + event + ";");
  }
  return {
    nativeCalls: "fn verify_events()->unit needs{native}{" + steps.join("\n") + "}\n",
    messages,
  };
}

// Reserve the last 258 workspace cells for dispatch, a length and key bytes.
// The scene persists between host calls. Only setup and repaint emit a tree.
const inbox = 4194304 - 258;
const paste = "e\u0301 ☕️ 👩🏽‍💻";
const editors = new Set(["grapheme", "richtext"]);

function insert(scene, value) {
  return `match ${scene}_scene_text(${value},true) {
    ok(index) {}
    err(code) { let stopped=fault("paste rejected",code); }
  }`;
}

function application(scene) {
  const text = editors.has(scene)
    ? `if action==5 {
          if first<=256 && first<bytes_remaining() {
              ${insert(scene, "bytes_from_cells(" + (inbox + 2) + ",first)")}
          } else { let stopped=fault("invalid text length",first); }
       };`
    : "";
  return `
fn main()->unit needs{native,stdout}{
    let action=cell(${inbox});
    let first=cell(${inbox + 1});
    if action==0 { ${scene}_scene_setup() };
    if action==2 {
        let tap=${scene}_scene_tap(first,cell(${inbox + 2}),true);
    };
    if action==3 { let tick=${scene}_scene_tick(first); };
    if action==4 {
        if first<=256 && first<bytes_remaining() {
            let key=bytes_from_cells(${inbox + 2},first);
            let handled=${scene}_scene_key(key,true);
        } else {
            let stopped=fault("invalid key length",first);
        }
    };
    ${text}
    if action<=1 { ${scene}_scene_paint(); ${scene}_scene_tree() }
}`;
}

// Batch native RGB output into 2,976 low bytes near the workspace end.
// Each batch spans two standard rows or one high-resolution row.
function dump(pixels) {
  assert.equal(pixels % 992, 0);
  return `
fn verify_dump()->unit needs{native,stdout}{
    for batch in range(${pixels / 992}) {
        for i in range(992) {
            let color=cell(65536+batch*992+i);
            let r=put_cell(4191328+i*3,color/65536);
            let g=put_cell(4191329+i*3,color/256);
            let b=put_cell(4191330+i*3,color);
        };
        let wrote=write_cells(4191328,2976);
    }
}
`;
}

function verify(scene) {
  assert.match(scene, /^[a-z][a-z_0-9]*$/);
  const [width, height] = highres.has(scene) ? [992, 736] : [496, 368];
  const pixels = width * height;
  const bytes = pixels * 3;
  const files = sources(scene);
  const { nativeCalls, messages } = replay(scene);
  const setup = scene + "_scene_setup()";
  const paint = scene + "_scene_paint();" + scene + "_scene_tree()";
  const extra = editors.has(scene)
    ? `; ${insert(scene, JSON.stringify(paste))}; ${paint}; verify_dump()`
    : "";
  const native = join(tmp, "native-" + scene + "-gallery");
  const driver = join(tmp, scene + "-gallery.oil");
  writeFileSync(
    driver,
    nativeCalls +
      dump(pixels) +
      `
fn main()->unit needs{native,stdout}{
    ${setup}; ${paint}; verify_dump();
    verify_events(); ${paint}; verify_dump()${extra}
}`,
  );
  run([seed, "build", ...files, driver, "-o", native]);
  const oracle = run([native]);
  writeFileSync(driver, application(scene));
  const args = ["--runtime", ...files, driver];
  const wasm = run([host, ...args]);
  if (guest.length)
    assert(wasm.equals(run([...guest, ...args])), "generator output differs");
  const output = [];
  const instance = new WebAssembly.Instance(new WebAssembly.Module(wasm), {
    oil: {
      emit_byte(b) {
        output.push(b);
      },
    },
  });
  const { memory, main } = instance.exports;
  const cells = new BigUint64Array(memory.buffer, 131072, 4194304);
  const phases = new Map([["initial", []], ["replayed", messages]]);
  if (editors.has(scene)) {
    const data = new TextEncoder().encode(paste);
    phases.set("paste", [[5n, BigInt(data.length), ...Array.from(data, BigInt)]]);
  }
  let cursor = 0;
  for (const [phase, actions] of phases) {
    output.length = 0;
    if (phase !== "initial") {
      for (const message of actions) {
        cells.set(message, inbox);
        main();
        cells.fill(0n, inbox);
      }
      assert.equal(output.length, 0, "unexpected event output");
      cells[inbox] = 1n;
    }
    main();
    assert.equal(cells[0], BigInt(width));
    assert.equal(cells[1], BigInt(height));
    const tree = Buffer.from(output);
    assert(tree.length > 0);
    assert(
      tree.equals(oracle.subarray(cursor, cursor + tree.length)),
      phase + " tree differs",
    );
    cursor += tree.length;
    const rgb = Buffer.alloc(bytes);
    for (let i = 0; i < pixels; i++)
      rgb.writeUIntBE(Number(cells[65536 + i]), i * 3, 3);
    assert(
      rgb.equals(oracle.subarray(cursor, cursor + bytes)),
      phase + " RGB differs",
    );
    cursor += bytes;
  }
  assert.equal(cursor, oracle.length);
}

for (const scene of scenes) {
  try {
    verify(scene);
  } catch (error) {
    console.error("Crude scene", scene);
    throw error;
  }
}
console.log(
  "Verified native and Wasm RGB frames and trees before and after replay for",
  scenes.length,
  "Crude scenes including", highres.size, "at 992 × 736",
);
