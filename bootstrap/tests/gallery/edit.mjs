// verify.sh supplies a private source snapshot. Only edit a fresh second copy.
import assert from "node:assert/strict";
import { cpSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";

mkdirSync("edited");
cpSync("original", "edited", { recursive: true });

function replace(path, before, after) {
  const file = "edited/" + path;
  const source = readFileSync(file, "utf8");
  assert.equal(source.split(before).length, 2, `Expected one occurrence of ${before} in ${path}`);
  writeFileSync(file, source.replace(before, after));
}

replace("examples/forms.oil", "plus(cell(41800), 400)", "plus(cell(41800), 450)");
replace("examples/precision.oil", '"0.25", "3.25"', '"0.125", "3.25"');
replace("src/nodegraph.oil",
  "wrap_sub(0, 16) } else { if equal(key, high) { 16 }",
  "wrap_sub(0, 12) } else { if equal(key, high) { 12 }");
replace("examples/planner.oil", "rgb(91, 73, 213)", "rgb(36, 127, 99)");
