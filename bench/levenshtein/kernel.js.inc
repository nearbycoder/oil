// Appended to the pinned bddicken/languages JS distance kernel in a temporary directory.
const words = require("node:fs").readFileSync(process.argv[2], "ascii").split("\n");
const start = process.hrtime.bigint();
const distances = new Uint32Array((words.length * (words.length - 1)) / 2);
let at = 0;
for (let i = 0; i < words.length; i++) {
  for (let j = i + 1; j < words.length; j++) {
    distances[at++] = levenshteinDistance(words[i], words[j]);
  }
}
const elapsed = process.hrtime.bigint() - start;
console.log(distances.reduce((sum, value) => sum + value, 0), elapsed.toString());
