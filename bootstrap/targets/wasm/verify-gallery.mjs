// Integration test only. Load the separate Crude checkout without modifying it.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const [root, seed, tmp, host, ...guest] = process.argv.slice(2);
const scenes = readFileSync(join(root, "examples/scenes.txt"), "utf8")
  .trim()
  .split(/\s+/);
assert(scenes.length > 0);
assert.equal(new Set(scenes).size, scenes.length);
const pixels = 496 * 368;
const bytes = pixels * 3;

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
  const files = lib.map((name) => join(root, "src", name + ".oil"));
  if (["precision", "rangepair"].includes(scene))
    files.push("../../lib/fixed/fixed.oil", "../../lib/fixed/decimal.oil");
  return [
    ...files,
    join(root, "src", scene + ".oil"),
    join(root, "examples", scene + ".oil"),
  ];
}

// Replay exactly the same Oil calls on both backends. Keep events in a
// separate function so the scene code sees the ordinary capability checks.
function replay(scene) {
  const input = readFileSync(join(root, "tests", scene + ".replay"), "utf8")
    .trim()
    .split(/\s+/);
  const steps = [];
  function position() {
    const n = input.shift();
    assert.match(n, /^\d+$/);
    return n;
  }
  while (input.length) {
    const key = input.shift();
    let event;
    if (key === "tap")
      event = "tap(" + position() + "," + position() + ",true)";
    else if (key === "at") event = "tick(" + position() + ")";
    else event = "key(" + JSON.stringify(key) + ",true)";
    steps.push("let e" + steps.length + "=" + scene + "_scene_" + event + ";");
  }
  return "fn verify_events()->unit needs{native}{" + steps.join("\n") + "}\n";
}

// Batch native RGB output into 2,976 low bytes near the workspace end.
// Crude draws at 65,536, with each 496 x 368 frame split into 184 pairs of rows.
const dump = `
fn verify_dump()->unit needs{native,stdout}{
    for batch in range(184) {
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

function verify(scene) {
  assert.match(scene, /^[a-z][a-z_0-9]*$/);
  const files = sources(scene);
  const events = replay(scene);
  const setup = scene + "_scene_setup()";
  const paint = scene + "_scene_paint();" + scene + "_scene_tree()";
  const native = join(tmp, "native-" + scene + "-gallery");
  const driver = join(tmp, scene + "-gallery.oil");
  writeFileSync(
    driver,
    events +
      dump +
      `
fn main()->unit needs{native,stdout}{
    ${setup}; ${paint}; verify_dump();
    verify_events(); ${paint}; verify_dump()
}`,
  );
  run([seed, "build", ...files, driver, "-o", native]);
  const oracle = run([native]);
  writeFileSync(
    driver,
    events +
      `
fn main()->unit needs{native,stdout}{
    if cell(4194303)==0 { ${setup} } else { verify_events() };
    ${paint}
}`,
  );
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
  let cursor = 0;
  for (const phase of ["initial", "replayed"]) {
    cells[4194303] = phase === "initial" ? 0n : 1n;
    output.length = 0;
    main();
    assert.equal(cells[0], 496n);
    assert.equal(cells[1], 368n);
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
  "Crude scenes",
);
